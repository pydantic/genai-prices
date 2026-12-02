"""Price Check tools composed for the public CLAI 2 gh-aw engine."""

import os

from pydantic_ai import Agent
from pydantic_ai.capabilities import LocalWorkspace, WebFetch
from pydantic_ai_harness import CDPBrowser, Coder
from pydantic_ai_harness.cdp_browser import EgressPolicy

from scripts.price_check_web_fetch import allowed_hosts, web_fetch

SHELL_ENV_NAMES = frozenset(
    {
        'ALL_PROXY',
        'CI',
        'GIT_AUTHOR_EMAIL',
        'GIT_AUTHOR_NAME',
        'GIT_COMMITTER_EMAIL',
        'GIT_COMMITTER_NAME',
        'GITHUB_ACTIONS',
        'GITHUB_REPOSITORY',
        'GITHUB_WORKSPACE',
        'GOMODCACHE',
        'GOPATH',
        'GOROOT',
        'GOTOOLCHAIN',
        'HTTP_PROXY',
        'HTTPS_PROXY',
        'NODE_EXTRA_CA_CERTS',
        'NODE_PATH',
        'NO_PROXY',
        'PRICE_CHECK_SCOPE_COMMAND',
        'REQUESTS_CA_BUNDLE',
        'RUNNER_TEMP',
        'SSL_CERT_FILE',
        'UV_CACHE_DIR',
        'UV_FROZEN',
        'UV_PYTHON',
        'all_proxy',
        'http_proxy',
        'https_proxy',
        'no_proxy',
    }
)


def browser() -> CDPBrowser[None]:
    """A headless Chrome for official pages that have no prices until their JavaScript has run.

    Chrome may only navigate to, and send data to, the exact official hosts `web_fetch` may fetch, not their
    subdomains. A page's own scripts, styles, fonts and images load from wherever the page names, since most pricing
    pages need a CDN to render; in the gh-aw container the firewall still limits those to its allowed domains.
    Chrome starts on the first browser tool call.
    Chrome's own sandbox needs kernel features the gh-aw container lacks, so the container is the boundary;
    set `PRICE_CHECK_CHROME_SANDBOX=1` to keep it on elsewhere.
    `PRICE_CHECK_BROWSER_DRIVER` names a decision model, such as `typesafe:jev-latest`, and adds the `drive` tool.
    """
    return CDPBrowser(
        defer_loading=True,
        policy=EgressPolicy(allowed_domains=list(allowed_hosts), include_subdomains=False),
        chrome_sandbox=os.environ.get('PRICE_CHECK_CHROME_SANDBOX') == '1',
        driver=os.environ.get('PRICE_CHECK_BROWSER_DRIVER') or None,
    )


agent = Agent(
    name='price-check',
    capabilities=[
        LocalWorkspace(
            '.',
            env={name: value for name, value in os.environ.items() if name in SHELL_ENV_NAMES},
        ),
        Coder(sub_agents=False),
        WebFetch(native=False, local=web_fetch),
        browser(),
    ],
)
