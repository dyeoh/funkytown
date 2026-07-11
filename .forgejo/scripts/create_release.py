"""Create a Forgejo release via the REST API.

Used by .forgejo/workflows/version-bump.yml — kept as a standalone
script rather than an inline shell heredoc, since a bash heredoc
terminator can't be indented (must sit at column 0) while a YAML
block scalar (`run: |`) requires every line, including the closing
delimiter, to keep the block's indentation — the two constraints
can't both be satisfied inline.

Requires env vars: VERSION, TOKEN, GITHUB_API_URL, GITHUB_REPOSITORY
(all already set by the Forgejo Actions runner except VERSION/TOKEN,
which the workflow passes explicitly).
"""

import json
import os
import urllib.request

version = os.environ["VERSION"]
with open("CHANGELOG.md", encoding="utf-8") as f:
    notes = f.read()

payload = json.dumps({
    "tag_name": version,
    "name": f"Release {version}",
    "body": notes,
}).encode()

url = f'{os.environ["GITHUB_API_URL"]}/repos/{os.environ["GITHUB_REPOSITORY"]}/releases'
req = urllib.request.Request(
    url,
    data=payload,
    method="POST",
    headers={
        "Authorization": f'token {os.environ["TOKEN"]}',
        "Content-Type": "application/json",
    },
)
with urllib.request.urlopen(req) as resp:
    print(resp.status, resp.read().decode())
