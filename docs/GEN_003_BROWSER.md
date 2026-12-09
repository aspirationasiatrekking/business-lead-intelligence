# Native browser development harness

Install Playwright and Chromium separately. Run `python -m scripts.verify_browser_renderer` with `BLI_ENV=development` and `BLI_BROWSER_FALLBACK=1`. Only the synthetic source and MockTransport are accepted. This does not enable browser rendering in directory jobs.

A native browser is not a network sandbox. Before integrating arbitrary website rendering, use a separately isolated host or enforce and independently test network and filesystem isolation. Never enable unrestricted browser rendering on the office worker.
