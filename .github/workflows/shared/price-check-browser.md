---
# scripts/price_check_agent.py needs CDPBrowser options that are not in a Pydantic AI release yet. Import this file
# after the public engine definition: its install step has to run after the engine's own.
pre-agent-steps:
  - name: Install the Pydantic AI build with the browser capability
    run: |
      # The engine's own step has installed its released packages. This replaces them with the pinned build that has
      # the CDPBrowser options scripts/price_check_agent.py uses. -P keeps the checkout off sys.path, as in that step.
      python3 -P -m pip install --quiet --user --disable-pip-version-check -r scripts/price_check_requirements.txt
      python3 -P -c "from pydantic_ai_harness import CDPBrowser, Coder"
      chrome="$(command -v google-chrome || command -v google-chrome-stable || command -v chromium || true)"
      if [ -n "$chrome" ]; then
        echo "CHROME_PATH=$chrome" >> "$GITHUB_ENV"
      else
        echo "::warning::Chrome is not installed, so the agent's browser tool will fail."
      fi
---
