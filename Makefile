# Targets are actions, not files (a stray `render/` dir must not satisfy
# the render target).
.PHONY: install render generate clean

install:
	python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

render:
	@test -n "$(APP)" || (echo "Usage: make render APP=YourApp [DEVICE=iphone|ipad|all]" && exit 1)
	.venv/bin/python render.py --app $(APP) --device $(or $(DEVICE),all)

# Back-compat alias for the old Pillow-era target name.
generate: render

clean:
	rm -rf output/
