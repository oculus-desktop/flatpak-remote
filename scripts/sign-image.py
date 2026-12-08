#!/usr/bin/env python3
"""Sign published images, in the "simple signing" format Flatpak checks for OCI remotes.

usage: sign-image.py <image-name> <sha256:digest>     one image just pushed
       sign-image.py --index <url or file>            every image in an index that isn't signed yet
The armored secret subkey is in OCULUS_SIGNING_KEY. Signatures are written to
state/signatures/<repository>@sha256=<hex>/signature-N, which gen-index.py serves as <pages>/sigs/.

Each image is signed under two names. Flatpak should expect the registry's name, but a system install expects the
index's host instead (https://github.com/flatpak/flatpak/issues/6962); it accepts whichever signature matches.
"""
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_config():
    lines = (ROOT / "config.env").read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))


def identities(cfg, repository):
    pages = urllib.parse.urlsplit(cfg["PAGES_URL"]).netloc
    return [f"{host}/{repository}:latest" for host in (cfg["REGISTRY_HOST"], pages)]


def signature_dir(root, repository, digest):
    return root / "state" / "signatures" / (repository + "@" + digest.replace(":", "="))


def payload(identity, digest):
    return json.dumps({"critical": {"identity": {"docker-reference": identity},
                                    "image": {"docker-manifest-digest": digest},
                                    "type": "atomic container signature"},
                       "optional": {"creator": "oculus-flatpak-remote"}})


class Signer:
    """A throwaway keyring holding the signing key."""

    def __init__(self, armored_key):
        self.home = tempfile.TemporaryDirectory()
        self.gpg(["--import"], armored_key.encode())

    def gpg(self, args, data):
        cmd = ["gpg", "--homedir", self.home.name, "--batch", "--no-tty", "--quiet", *args]
        return subprocess.run(cmd, input=data, check=True, capture_output=True).stdout

    def sign(self, text):
        return self.gpg(["--sign", "--output", "-"], text.encode())

    def close(self):
        subprocess.run(["gpgconf", "--homedir", self.home.name, "--kill", "all"], capture_output=True)
        self.home.cleanup()


def sign(signer, cfg, repository, digest, root=ROOT):
    if not re.fullmatch(r"[a-z0-9._/-]+", repository) or ".." in repository:
        raise ValueError(f"bad repository name {repository!r}")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError(f"bad digest {digest!r}")
    out = signature_dir(root, repository, digest)
    out.mkdir(parents=True, exist_ok=True)
    for number, identity in enumerate(identities(cfg, repository), 1):
        (out / f"signature-{number}").write_bytes(signer.sign(payload(identity, digest)))


def index_images(source):
    if source.startswith("https://"):
        with urllib.request.urlopen(source, timeout=60) as response:
            index = json.load(response)
    else:
        index = json.loads(pathlib.Path(source).read_text())
    return [(entry["Name"], image["Digest"]) for entry in index["Results"] for image in entry["Images"]]


def main(argv):
    key, cfg = os.environ.get("OCULUS_SIGNING_KEY"), load_config()
    if len(argv) != 3 or not key:
        print(__doc__, file=sys.stderr)
        return 2
    if argv[1] == "--index":
        images = [i for i in index_images(argv[2]) if not signature_dir(ROOT, *i).is_dir()]
    else:
        images = [(f"{cfg['REGISTRY_NS']}/{argv[1].lower()}", argv[2])]
    signer = Signer(key)
    try:
        for repository, digest in images:
            sign(signer, cfg, repository, digest)
            print(f"signed {repository}@{digest}")
    finally:
        signer.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
