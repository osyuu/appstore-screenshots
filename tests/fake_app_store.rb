# frozen_string_literal: true

# An App Store Connect in memory, for running the real deliver without a key.
# It starts from $HOME/store.json and keeps its content between the processes
# of one upload, until store.json describes other versions. $HOME/after.json
# holds the content, and every change since that file was last removed.

require "json"
require "digest/md5"
require "fastlane"
require "deliver"
require "socket"

module FakeStore
  STATE = JSON.parse(File.read(File.join(Dir.home, "store.json")))
  START = STATE.values_at("live", "editable", "other", "broken_images")
  AFTER = File.join(Dir.home, "after.json")
  MEMORY = File.join(Dir.home, "store.memory")
  CHANGES = Queue.new

  def self.change(*what)
    CHANGES << what
    raise "Apple said no" if STATE["fail_on"] == what.first
    wait if STATE["wait_on"] == what.first
  end

  # Until a signal comes.
  def self.wait
    File.write(File.join(Dir.home, "waiting"), Process.pid)
    sleep(60)
  end

  class Shot < Spaceship::ConnectAPI::AppScreenshot
    attr_accessor :set

    def delete!(**)
      FakeStore.change("delete image", set.language, file_name)
      set.app_screenshots.delete(self)
    end

    # An image has no address until Apple has finished it.
    def image_asset
      return if !complete? || set.app_screenshots.index(self) < STATE["lost_images"].to_i

      { "templateUrl" => "http://images.invalid/#{id}/{w}x{h}.{f}", "width" => 1, "height" => 2 }
    end
  end

  # Takes no image. spaceship's own waiting runs against it, without the pauses.
  module BrokenServer
    def self.post_app_screenshot(**) = raise("Server error got 500")
  end
  REAL_CREATE = Spaceship::ConnectAPI::AppScreenshot.method(:create)
  Spaceship::ConnectAPI::AppScreenshot.define_singleton_method(:sleep) { |_| nil }
  Spaceship::ConnectAPI::AppScreenshotSet.define_singleton_method(:get) { |**| Struct.new(:app_screenshots).new([]) }
  # `server_error` in store.json is true, or [language, file] for one image that fails once.
  Spaceship::ConnectAPI::AppScreenshot.define_singleton_method(:create) do |app_screenshot_set_id:, path:, **|
    set = app_screenshot_set_id
    name = File.basename(path)
    once = STATE["server_error"] == [set.language, name]
    STATE["server_error"] = nil if once
    REAL_CREATE.call(client: BrokenServer, app_screenshot_set_id: "set", path: path) if once || STATE["server_error"] == true
    set.add(name, name, Digest::MD5.file(path).hexdigest, "COMPLETE")
  end

  class ShotSet
    attr_reader :screenshot_display_type, :app_screenshots

    def initialize(localization, type, count)
      @localization = localization
      @screenshot_display_type = type
      @app_screenshots = []
      state = language == STATE["broken_images"] ? "FAILED" : "COMPLETE"
      count.times { |i| add("old-#{type}-#{i}", "old#{count - 1 - i}.png", "old#{i}", state) }
    end

    def add(id, name, checksum, state)
      shot = Shot.new(id, { "fileName" => name, "sourceFileChecksum" => checksum, "assetDeliveryState" => { "state" => state } })
      shot.set = self
      @app_screenshots << shot
    end

    def language = @localization.locale
    def apple_tv? = false
    def imessage? = false

    def delete!
      FakeStore.change("delete images", @localization.locale, screenshot_display_type)
      @localization.sets.delete(self)
    end

    def upload_screenshot(path:, **)
      name = File.basename(path)
      FakeStore.change("upload image", @localization.locale, screenshot_display_type, name)
      raise "Apple lost this image" if STATE["lose_image"] == [@localization.locale, name]

      Spaceship::ConnectAPI::AppScreenshot.create(app_screenshot_set_id: self, path: path)
    end

    def reorder_screenshots(app_screenshot_ids:)
      FakeStore.change("reorder images", @localization.locale, screenshot_display_type)
      @app_screenshots.sort_by! { |shot| app_screenshot_ids.index(shot.id) }
    end
  end

  class Localization
    TEXTS = %w[description keywords whats_new support_url marketing_url promotional_text
               name subtitle privacy_policy_url privacy_policy_text].freeze
    attr_reader :locale, :texts, :sets

    # A language that was just added has no `owner` and no text.
    def initialize(locale, owner = nil, sets = {})
      @locale = locale
      @texts = TEXTS.to_h { |name| [name, owner && "#{locale} #{name} of #{owner}"] }
      @sets = sets.map { |type, count| ShotSet.new(self, type, count) }
    end

    TEXTS.each { |name| define_method(name) { @texts[name] } }

    def update(attributes:)
      FakeStore.change("text", locale, attributes)
      @texts.merge!(attributes.transform_keys(&:to_s))
    end

    def get_app_screenshot_sets = sets.dup

    def create_app_screenshot_set(attributes:)
      ShotSet.new(self, attributes[:screenshotDisplayType], 0).tap { |set| sets << set }
    end
  end

  # What deliver would delete if its defaults for these were left alone.
  Setting = Struct.new(:name) do
    def delete! = FakeStore.change("delete #{name}")
  end

  class Version
    attr_reader :id, :version_string, :app_version_state, :localizations

    def initialize(data)
      @id, @version_string, @app_version_state, @review = data.values_at("id", "version", "state", "review")
      @localizations = data["languages"].map do |locale, sets|
        Localization.new(locale, version_string, sets)
      end
    end

    def copyright = "someone"
    def app_clip_default_experience = nil
    def get_app_store_version_localizations = localizations.dup
    def fetch_app_store_version_phased_release = Setting.new("phased release")
    def fetch_reset_ratings_request = Setting.new("rating reset")

    def fetch_app_store_review_detail
      Struct.new(*Deliver::UploadMetadata::REVIEW_INFORMATION_VALUES.values.map(&:to_sym), keyword_init: true)
            .new(**(@review || {}).transform_keys(&:to_sym))
    end

    def create_app_store_version_localization(attributes:)
      FakeStore.change("add language", attributes[:locale])
      localizations << Localization.new(attributes[:locale])
    end

    def update(attributes:)
      FakeStore.change("version", attributes) unless attributes.empty?
    end

    def dump
      localizations.to_h do |l|
        [l.locale, { texts: l.texts, images: l.sets.to_h { |s| [s.screenshot_display_type, s.app_screenshots.map(&:file_name)] } }]
      end
    end
  end

  class Info
    attr_reader :state

    def initialize(version)
      state = version.app_version_state
      @state = state.start_with?("PENDING_") ? "PENDING_RELEASE" : state
      @localizations = version.localizations.map { |l| Localization.new(l.locale, version.version_string) }
    end

    def get_app_info_localizations = @localizations.dup

    def create_app_info_localization(attributes:)
      raise "Apple needs a name for #{attributes[:locale]}" unless attributes[:name]

      FakeStore.change("add info language", attributes[:locale])
      @localizations << Localization.new(attributes[:locale])
    end

    def update_categories(category_id_map:)
      FakeStore.change("categories", category_id_map) unless category_id_map.empty?
    end

    def subtitles = @localizations.to_h { |l| [l.locale, l.subtitle] }

    %i[primary_category primary_subcategory_one primary_subcategory_two
       secondary_category secondary_subcategory_one secondary_subcategory_two].each do |name|
      define_method(name) { nil }
    end
  end

  started, content = File.exist?(MEMORY) ? Marshal.load(File.binread(MEMORY)) : nil
  unless started == START
    versions = [STATE["live"], STATE["editable"], *STATE["other"]].compact.map { |data| Version.new(data) }
    content = [versions, versions.map { |version| Info.new(version) }]
  end
  VERSIONS, INFOS = content

  class Answer < Array
    def to_models = self
    def models_up_to(max) = max ? first(max) : self
  end

  # Only the requests are replaced, so that spaceship picks the live and the
  # editable version by its own list of states.
  module Requests
    def get_app_store_versions(filter: {}, limit: nil, **)
      states = filter[:appVersionState]&.split(",")
      found = VERSIONS.select { |version| states.nil? || states.include?(version.app_version_state) }
      Answer.new(limit ? found.first(limit) : found)
    end

    def get_app_infos(**) = Answer.new(INFOS)
  end
end

Spaceship::ConnectAPI.singleton_class.prepend(FakeStore::Requests)
Spaceship::ConnectAPI::App.define_singleton_method(:find) do |id, **|
  Spaceship::ConnectAPI::App.new("app", { "name" => "Demo" }) if id == "com.example.demo"
end
URI::HTTP.define_method(:read) do
  FakeStore.wait if FakeStore::STATE["wait_on"] == "download"
  "image from #{self}"
end
FastlaneCore::Shell.define_method(:confirm) do |_|
  FakeStore.wait if FakeStore::STATE["wait_on"] == "preview"
  FakeStore::STATE.fetch("confirm", true)
end
# Anything not replaced above must fail instead of reaching Apple.
TCPSocket.define_singleton_method(:open) { |*| raise "The test tried to use the network" }
Socket.define_singleton_method(:tcp) { |*| raise "The test tried to use the network" }

at_exit do
  before = File.exist?(FakeStore::AFTER) ? JSON.parse(File.read(FakeStore::AFTER))["changes"] : []
  app = Spaceship::ConnectAPI::App.find("com.example.demo")
  File.write(FakeStore::AFTER, JSON.generate(
    changes: before + Array.new(FakeStore::CHANGES.size) { FakeStore::CHANGES.pop },
    editable: app.get_edit_app_store_version&.dump,
    subtitles: app.fetch_edit_app_info&.subtitles
  ))
  File.binwrite(FakeStore::MEMORY, Marshal.dump([FakeStore::START, [FakeStore::VERSIONS, FakeStore::INFOS]]))
end
