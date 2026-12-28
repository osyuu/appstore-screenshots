# frozen_string_literal: true

# Everything that talks to App Store Connect. store.py runs it with
# `bundle exec ruby app_store_connect.rb REQUEST.json`; the answer goes to the
# file named in request["response"]. Decisions belong in store.py, where they
# are tested without a key.

require "json"
# fastlane reads this while it loads. With its default of 10 at a time, Apple's
# server answered some images with error 500.
ENV["DELIVER_NUMBER_OF_THREADS"] = "3"
require "fastlane"
require "deliver"
require "deliver/setup"

module AppStoreConnect
  UI = FastlaneCore::UI
  PLATFORM = "ios"
  GIVE_UP_MINUTES = 2

  class Declined < StandardError; end

  # Replaces the check that deliver runs before its first change. deliver's own
  # version is skipped by `force`, and when the preview cannot be built it goes
  # on after any answer, "n" included.
  module PreviewGate
    private

    def validate_html(screenshots)
      # The preview lists the languages that have a description. An empty one is
      # never uploaded, but keeps a language with a skipped description visible.
      options[:description] = AppStoreConnect.languages.to_h { |l| [l, ""] }.merge(options[:description] || {})
      page = Deliver::HtmlGenerator.new.render(options, screenshots, Dir.pwd)
      system("open", page)
      raise Declined unless UI.confirm("Upload what the preview in the browser shows?")

      AppStoreConnect.changed!
    end
  end

  # deliver sorts the images of every language in the store, and when an upload
  # needs a retry it deletes unfinished ones in every language. Without this,
  # languages that are not in the config would lose images or their order.
  module OnlyOurLanguages
    def upload_screenshots(localizations, *args, **options)
      super(ours(localizations), *args, **options)
    end

    def sort_screenshots(localizations)
      super(ours(localizations))
    end

    private

    def ours(localizations)
      localizations.select { |l| AppStoreConnect.languages.include?(l.locale) }
    end
  end

  # When Apple's server fails, spaceship waits for each image, and deliver then
  # tries the missing ones four more times. That is right for a single failure,
  # but would take hours in an outage. This tells the two apart.
  module Outage
    LIMIT = 5 # images in a row
    LOCK = Mutex.new
    @in_a_row = 0
    @arrived = false

    class << self
      attr_reader :error

      def arrived
        LOCK.synchronize do
          @in_a_row = 0
          @arrived = true
        end
      end

      def gave_up(message)
        LOCK.synchronize do
          @in_a_row += 1
          @last = message
          @error ||= message if @in_a_row >= LIMIT
        end
      end

      # A round in which images failed and none arrived is an outage too, also
      # when there were fewer than LIMIT left to send.
      def end_round
        LOCK.synchronize do
          @error ||= @last if @in_a_row.positive? && !@arrived
          @in_a_row = 0
          @arrived = false
        end
      end
    end

    module Image
      def create(**)
        raise Outage.error if Outage.error

        start = Process.clock_gettime(Process::CLOCK_MONOTONIC)
        begin
          super.tap { Outage.arrived }
        rescue StandardError => e
          waited = Process.clock_gettime(Process::CLOCK_MONOTONIC) - start
          # spaceship counts in whole seconds, so it can stop up to one second early.
          Outage.gave_up(e.message) if waited >= GIVE_UP_MINUTES * 60 - 1
          raise
        end
      end
    end

    # deliver calls this after each round of uploads, before it tries again.
    module Upload
      def wait_for_complete(*)
        Outage.end_round
        if Outage.error
          raise "App Store Connect kept failing for #{GIVE_UP_MINUTES} minutes (#{Outage.error}). " \
                "That is a problem at Apple, so wait a while before you try again"
        end

        super
      end
    end
  end

  class << self
    attr_accessor :languages, :response_path
    attr_reader :changed

    # Call this before the first change. It is written at once, because the
    # process can be killed at any later moment.
    def changed!
      @changed = true
      File.write(response_path, JSON.generate(changed: true))
    end

    def answer(request)
      connect(request["api_key_path"])
      @app = Spaceship::ConnectAPI::App.find(request["app_id"])
      raise "App Store Connect has no app #{request['app_id']} that this key can see" unless @app

      case request["action"]
      when "info" then info(request)
      when "download" then download(request)
      when "deliver" then deliver(request)
      end
    end

    private

    def connect(path)
      Spaceship::ConnectAPI.token = Spaceship::ConnectAPI::Token.from(filepath: path)
    rescue StandardError => e
      # Only the class: a parser's message can quote the key.
      raise "The API key in #{path} cannot be used (#{e.class})"
    end

    def info(request)
      live = @app.get_live_app_store_version
      editable = @app.get_edit_app_store_version
      editable_info = @app.fetch_edit_app_info
      {
        unsupported_languages: request["languages"] - Deliver::Languages::ALL_LANGUAGES,
        versions: @app.get_app_store_versions(filter: { platform: Spaceship::ConnectAPI::Platform::IOS }).map { |v| identify(v) },
        live: live && identify(live),
        editable: editable && describe(editable, editable_info || @app.fetch_live_app_info),
        # null if the app information cannot be edited.
        app_info_languages: editable_info&.get_app_info_localizations&.map(&:locale),
        # By a staged file, because deliver also looks at the file name.
        image_sets: request["device_images"].transform_values { |path| Deliver::AppScreenshot.calculate_display_type(path) }
      }
    end

    def identify(version)
      { id: version.id, version: version.version_string, state: version.app_version_state }
    end

    # texts: language => field => text, with the subtitle and the other fields
    #        of the app information, which can have more languages.
    # images: language => image set => images in order. It has every language of
    #         the version, also those without images.
    def describe(version, app_info)
      localizations = version.get_app_store_version_localizations
      texts = {}
      [[localizations, Deliver::UploadMetadata::LOCALISED_VERSION_VALUES],
       [app_info&.get_app_info_localizations || [], Deliver::UploadMetadata::LOCALISED_APP_VALUES]].each do |found, fields|
        found.each do |localization|
          (texts[localization.locale] ||= {}).merge!(fields.transform_values { |name| localization.public_send(name) })
        end
      end
      images = localizations.to_h { |localization| [localization.locale, {}] }
      Deliver::AppScreenshotIterator.new(localizations).each_app_screenshot_set do |localization, set|
        images[localization.locale][set.screenshot_display_type] = (set.app_screenshots || []).map do |image|
          { name: image.file_name, checksum: image.source_file_checksum, state: (image.asset_delivery_state || {})["state"] }
        end
      end
      { **identify(version), texts: texts, images: images }
    end

    def download(request)
      versions = { "live" => @app.get_live_app_store_version, "editable" => @app.get_edit_app_store_version }
      kind = request["kinds"].find { |name| versions[name] }
      raise "The app has no #{request['kinds'].join(' and no ')} version, so there is nothing to save" unless kind

      version = versions[kind]
      live = kind == "live"
      app_info = live ? @app.fetch_live_app_info : @app.fetch_edit_app_info || @app.fetch_live_app_info
      # Before the download, or an image that Apple finishes meanwhile would
      # look like one that was not saved.
      description = describe(version, app_info)

      Deliver.cache = { app: @app }
      options = { platform: PLATFORM, use_live_version: live }
      Deliver::Setup.new.generate_metadata_files(@app, version, request["metadata_path"], options)
      # Not DownloadScreenshots.run: it turns every error into a message.
      Deliver::DownloadScreenshots.download(options, request["screenshots_path"])
      { kind: kind, version: description }
    end

    def deliver(request)
      unless Deliver::Runner.private_method_defined?(:validate_html)
        raise "This fastlane version has no preview step to ask for confirmation"
      end

      unless OnlyOurLanguages.instance_methods(false).all? { |name| Deliver::UploadScreenshots.method_defined?(name) }
        raise "This fastlane version uploads images in a way that could change other languages"
      end

      self.languages = request["languages"]
      Deliver::Runner.prepend(PreviewGate)
      Deliver::UploadScreenshots.prepend(OnlyOurLanguages)
      ENV["SPACESHIP_SCREENSHOT_UPLOAD_TIMEOUT"] = GIVE_UP_MINUTES.to_s
      Spaceship::ConnectAPI::AppScreenshot.singleton_class.prepend(Outage::Image)
      Deliver::UploadScreenshots.prepend(Outage::Upload)
      Deliver::Runner.new(FastlaneCore::Configuration.create(available_options, settings(request))).run
      {}
    end

    # deliver's default for these two is false, and it takes false as "delete
    # the phased release or the rating reset that was set up in the store".
    def available_options
      Deliver::Options.available_options.each do |option|
        option.default_value = nil if %i[phased_release reset_ratings].include?(option.key)
      end
    end

    # deliver reads any option missing here from a DELIVER_* variable. store.py
    # passes none of those on; the ones that could do harm are fixed here too.
    def settings(request)
      {
        api_key_path: request["api_key_path"],
        app_identifier: request["app_id"],
        platform: PLATFORM,
        metadata_path: request["metadata_path"],
        screenshots_path: request["screenshots_path"],
        skip_metadata: !request["text"],
        skip_screenshots: !request["images"],
        submit_for_review: false,
        skip_binary_upload: true,
        overwrite_screenshots: true,
        force: false,
        skip_app_version_update: true,
        edit_live: false,
        use_live_version: false,
        verify_only: false,
        reject_if_possible: false,
        sync_screenshots: false,
        # Precheck also runs without a submission, and its in-app purchase
        # check always fails with an API key.
        run_precheck_before_submit: false,
        # store.py has just seen the version, so waiting for one is pointless;
        # the default waits for many minutes.
        version_check_wait_retry_limit: 2
      }
    end
  end
end

if $PROGRAM_NAME == __FILE__
  # `kill` and Ctrl-C can arrive twice, from the terminal and from store.py.
  # The second one must not cut off the answer.
  signals = %w[INT TERM HUP]
  signals.each do |name|
    trap(name) do
      signals.each { |other| trap(other, "IGNORE") }
      raise SignalException, "SIG#{name}"
    end
  end
  request = JSON.parse(File.read(ARGV.fetch(0)))
  AppStoreConnect.response_path = request["response"]
  begin
    response = AppStoreConnect.answer(request)
  rescue Exception => e # rubocop:disable Lint/RescueException -- Ctrl-C must be answered too
    message = e.is_a?(FastlaneCore::Interface::FastlaneError) || e.instance_of?(RuntimeError) ? e.message : "#{e.class}: #{e.message}"
    response = { error: message, declined: e.is_a?(AppStoreConnect::Declined) }
  end
  File.write(request["response"], JSON.generate(response.merge(changed: AppStoreConnect.changed || false)))
  exit(response[:error] ? 1 : 0)
end
