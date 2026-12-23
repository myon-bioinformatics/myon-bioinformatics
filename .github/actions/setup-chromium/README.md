# Playwright Chromium in CI

Call the action after configuring the Playwright package used by the tests. The CLI can come from a Python or Node environment.

```yaml
- uses: myon-bioinformatics/myon-bioinformatics/.github/actions/setup-chromium@main
  with:
    cli: uv run --locked --group gradio python -m playwright
    profile: shell
    install-deps: "false"
    cache: "true"
```

Choose `shell` for Playwright's default headless browser. Choose `full` when the same job also uses `channel="chromium"` or headed Chromium. Playwright installs every binary its version needs, including helper binaries.

The optional Actions cache is scoped to the caller's repository. Its key includes the installed Playwright version, Chromium profile, runner architecture, and Linux distribution and release. Default-branch pushes can save browser assets, and PRs can restore them. Playwright still checks the installation on cache hits. Linux libraries follow the caller's `install-deps` setting. With it on, the debs apt fetched are cached whatever `cache` says, keyed by the runner image version, Playwright version and dependency target; a hit installs them with no mirror access, and a miss fetches with apt retries, restarting a fetch pass that runs past 60 seconds on a new connection. Setup logs report the durations of dependency setup and browser asset setup separately. Compare browser setup plus cache restore time with a fresh CDN install before enabling the cache in additional lanes.
