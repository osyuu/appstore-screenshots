# Any Python 3.9+ with PyYAML works — override PYTHON to match your setup:
#   make render APP=X PYTHON="uv run"            # uv, installs PyYAML itself
#   make render APP=X PYTHON=.venv/bin/python    # classic venv
#   make render APP=X                            # system python3 (default)
PYTHON ?= python3

# Recipes read these from the environment as "$$APP". Written as $(APP), a
# value with spaces or shell characters would run as part of the command.
export APP DEVICE LOCALE

# Targets are actions, not files (a stray `render/` dir must not satisfy
# the render target).
.PHONY: install render generate clean

# Installs PyYAML with pip into whatever $(PYTHON) is. uv users can skip
# this entirely: `uv run render.py ...` installs it on the fly.
install:
	$(PYTHON) -m pip install -r requirements.txt

render:
	@test -n "$$APP" || (echo "Usage: make render APP=YourApp [DEVICE=iphone|ipad|all] [LOCALE=ja] [PYTHON=...]" && exit 1)
	$(PYTHON) render.py --app="$$APP" --device="$${DEVICE:-all}" --locale="$$LOCALE"

# Back-compat alias for the old Pillow-era target name.
generate: render

clean:
	rm -rf output/
