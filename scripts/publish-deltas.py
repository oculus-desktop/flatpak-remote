#!/usr/bin/env python3
"""Publish Flatpak deltas for the image that is :latest, so machines on an earlier one download only what changed.

usage: publish-deltas.py <image-name> [sha256:digest of an earlier image...]
  The digests name images published before, newest first: at least the one :latest has just replaced. The ones the
  deltas published last time were made from are kept, up to KEEP earlier images in all.
Environment: GHCR_USER, GHCR_TOKEN (as publish-oci.sh); TAR_DIFF_DIR, holding tar-diff and tar-patch
(containers/tar-diff); REGISTRY_URL to use another registry than config.env's.

Flatpak looks for the deltas in the image's repository under the tag _deltaindex: an index naming, for the new image's
digest, a manifest with one tar-diff per layer and per earlier image. It takes those made from the image it has
installed and rebuilds each layer from its files, and a delta that fails to apply fails the whole update, with no
fallback to the full layer. So every delta is applied here first, to the earlier image's files, and published only if
that gives back its layer.
"""
import base64
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
MT_MANIFEST = "application/vnd.oci.image.manifest.v1+json"
MT_INDEX = "application/vnd.oci.image.index.v1+json"
MT_CONFIG = "application/vnd.redhat.delta.config.v1+json"
MT_TARDIFF = "application/vnd.redhat.tar-diff"
MAGIC = b"tardf1\n\0"  # the only format Flatpak reads
TARGET = "io.github.containers.delta.target"
SOURCES = "com.oculusdesktop.delta.sources"  # ours: the earlier images' digests, for the next run
KEEP = 4  # earlier images to make deltas from; each one costs a few minutes of the publishing run


def sha256(path):
    with open(path, "rb") as f:
        return "sha256:" + hashlib.file_digest(f, "sha256").hexdigest()


def blob_path(image, digest):
    return pathlib.Path(image) / "blobs" / digest.replace(":", "/")


def read_image(image):
    """(layers, diff_ids) of the single image in an OCI layout."""
    def blob(digest):
        return json.loads(blob_path(image, digest).read_text())

    index = json.loads((pathlib.Path(image) / "index.json").read_text())
    manifest = blob(index["manifests"][0]["digest"])
    return manifest["layers"], blob(manifest["config"]["digest"])["rootfs"]["diff_ids"]


def unpack(image, layers, out):
    """The image's files/ as Flatpak installs them: every layer over the ones before it."""
    for layer in layers:
        with tarfile.open(blob_path(image, layer["digest"])) as tar:
            for member in tar:
                if member.name != "files" and not member.name.startswith("files/"):
                    continue
                path = os.path.join(out, member.name)
                if os.path.lexists(path) and not (member.isdir() and os.path.isdir(path)):
                    os.remove(path)
                tar.extract(member, out, filter="tar")


def empty_files(root):
    """Installed files with nothing in them. tar-diff must not read one: a layer that empties an earlier layer's file
    (a cache a scriptlet would have written) is overlooked, and the delta then expects the old contents."""
    return sorted(os.path.relpath(path, root) for directory, _, files in os.walk(root) for name in files
                  if os.path.isfile(path := os.path.join(directory, name)) and not os.path.getsize(path))


def source_digests(target, given, published):
    """The earlier images to make deltas from, newest first. `published` is last time's delta manifest, or None."""
    notes = (published or {}).get("annotations", {})
    kept = [notes.get(TARGET, ""), *notes.get(SOURCES, "").split(",")]
    return [digest for digest in dict.fromkeys([*given, *kept]) if digest and digest != target][:KEEP]


def make_deltas(previous, new, tools, work):
    """[(path, from diff_id, to diff_id)] for the layers of `new` whose delta is smaller and checks out."""
    old_layers, old_ids = read_image(previous)
    new_layers, new_ids = read_image(new)
    installed = os.path.join(work, "installed")
    unpack(previous, old_layers, installed)
    sources = [str(blob_path(previous, layer["digest"])) for layer in old_layers]
    options = ["--source-prefix=files/", *(f"--ignore-source-prefix={path}" for path in empty_files(installed))]
    deltas = []
    print(f"from the image ending in {old_ids[-1][:19]}:", flush=True)
    for number, (layer, diff_id) in enumerate(zip(new_layers, new_ids)):
        delta = os.path.join(work, f"{number}.tardiff")
        rebuilt = os.path.join(work, "rebuilt.tar")
        subprocess.run([os.path.join(tools, "tar-diff"), *options, "-tmp-dir", work, *sources,
                        str(blob_path(new, layer["digest"])), delta], check=True)
        with open(delta, "rb") as f:
            if f.read(len(MAGIC)) != MAGIC:
                raise SystemExit("tar-diff wrote a format Flatpak can't read")
        size = os.path.getsize(delta)
        if size >= layer["size"]:
            print(f"layer {number}: the delta is no smaller, leaving it out")
            continue
        patched = subprocess.run([os.path.join(tools, "tar-patch"), delta, installed, rebuilt]).returncode == 0
        if not patched or sha256(rebuilt) != diff_id:
            # A GitHub Actions annotation: this layer is downloaded in full, the others' deltas still count
            print(f"::warning::layer {number}: the delta doesn't give the layer back, leaving it out")
            continue
        os.remove(rebuilt)
        print(f"layer {number}: {size / 1e6:.1f} MB instead of {layer['size'] / 1e6:.1f} MB")
        # Flatpak knows what a machine has by the last layer of the image it installed
        deltas.append((delta, old_ids[-1], diff_id))
    return deltas


def delta_manifest(target, config, deltas):
    """`config` and each of `deltas` are (digest, size), the latter followed by the from and to diff_ids."""
    return {
        "schemaVersion": 2,
        "mediaType": MT_MANIFEST,
        "config": {"mediaType": MT_CONFIG, "digest": config[0], "size": config[1]},
        "layers": [{"mediaType": MT_TARDIFF, "digest": digest, "size": size,
                    "annotations": {"io.github.containers.delta.from": old, "io.github.containers.delta.to": new}}
                   for digest, size, old, new in deltas],
        "annotations": {TARGET: target},
    }


def delta_index(target, digest, size):
    return {"schemaVersion": 2, "mediaType": MT_INDEX,
            "manifests": [{"mediaType": MT_MANIFEST, "digest": digest, "size": size, "annotations": {TARGET: target}}]}


class Registry:
    """The few calls of the registry API needed to push blobs and manifests to one repository."""

    def __init__(self, url, repository, user=None, password=None):
        self.base = f"{url.rstrip('/')}/v2/{repository}"
        self.repository = repository
        self.basic = user and "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
        self.authorization = None

    def token(self, challenge):
        fields = dict(part.split("=", 1) for part in challenge.removeprefix("Bearer ").split(",") if "=" in part)
        query = {"service": fields.get("service", "").strip('"'), "scope": f"repository:{self.repository}:pull,push"}
        request = urllib.request.Request(fields["realm"].strip('"') + "?" + urllib.parse.urlencode(query))
        if self.basic:
            request.add_unredirected_header("Authorization", self.basic)
        with urllib.request.urlopen(request, timeout=60) as response:
            return "Bearer " + json.load(response)["token"]

    def call(self, method, url, data=None, content_type=None, accept=None):
        for attempt in (1, 2):
            request = urllib.request.Request(url, data=data, method=method)
            if content_type:
                request.add_header("Content-Type", content_type)
            if accept:
                request.add_header("Accept", accept)
            if self.authorization:
                # Not sent on to the storage a redirect may point at
                request.add_unredirected_header("Authorization", self.authorization)
            try:
                with urllib.request.urlopen(request, timeout=600) as response:
                    return response.status, response.headers, response.read()
            except urllib.error.HTTPError as e:
                if e.code == 401 and attempt == 1:
                    self.authorization = self.token(e.headers["WWW-Authenticate"])
                    continue
                if e.code == 404 and method in ("HEAD", "GET"):
                    return 404, e.headers, b""
                raise

    def blob(self, data):
        digest = "sha256:" + hashlib.sha256(data).hexdigest()
        if self.call("HEAD", f"{self.base}/blobs/{digest}")[0] == 404:
            _, headers, _ = self.call("POST", f"{self.base}/blobs/uploads/", data=b"")
            location = urllib.parse.urljoin(self.base, headers["Location"])
            location += ("&" if "?" in location else "?") + urllib.parse.urlencode({"digest": digest})
            self.call("PUT", location, data=data, content_type="application/octet-stream")
        return digest, len(data)

    def get_manifest(self, reference, media_type):
        """The manifest's bytes, or None if there is none."""
        status, _, body = self.call("GET", f"{self.base}/manifests/{reference}", accept=media_type)
        return None if status == 404 else body

    def manifest(self, document, reference=None):
        data = json.dumps(document).encode()
        digest = "sha256:" + hashlib.sha256(data).hexdigest()
        self.call("PUT", f"{self.base}/manifests/{reference or digest}", data=data, content_type=document["mediaType"])
        return digest, len(data)


def published_deltas(registry):
    """The delta manifest published last time, or None."""
    index = registry.get_manifest("_deltaindex", MT_INDEX)
    if index is None:
        return None
    manifest = registry.get_manifest(json.loads(index)["manifests"][0]["digest"], MT_MANIFEST)
    return manifest and json.loads(manifest)


def fetch(url, repository, digest, out):
    """The image as an OCI layout in `out`; False if it can't be had."""
    registry = urllib.parse.urlsplit(url)
    options = ["--src-tls-verify=false"] if registry.scheme == "http" else []
    if os.environ.get("GHCR_TOKEN"):
        options.append(f"--src-creds={os.environ.get('GHCR_USER') or 'oculus-desktop'}:{os.environ['GHCR_TOKEN']}")
    return subprocess.run(["skopeo", "copy", "--quiet", *options,
                           f"docker://{registry.netloc}/{repository}@{digest}", f"oci:{out}:latest"]).returncode == 0


def main(argv):
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    name, given = argv[1], argv[2:]
    cfg = dict(line.split("=", 1) for line in (ROOT / "config.env").read_text().splitlines()
               if "=" in line and not line.startswith("#"))
    url = os.environ.get("REGISTRY_URL") or f"https://{cfg['REGISTRY_HOST']}"
    repository = f"{cfg['REGISTRY_NS']}/{name.lower()}"
    registry = Registry(url, repository, os.environ.get("GHCR_USER"), os.environ.get("GHCR_TOKEN"))
    latest = registry.get_manifest("latest", MT_MANIFEST)
    if latest is None:
        raise SystemExit(f"{name} has no published image")
    target = "sha256:" + hashlib.sha256(latest).hexdigest()
    used, seen, pushed = [], set(), []
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR") or "/var/tmp") as work:
        new = os.path.join(work, "new.oci")
        if not fetch(url, repository, target, new):
            raise SystemExit(f"can't fetch {name}@{target}")
        for digest in source_digests(target, given, published_deltas(registry)):
            # One earlier image at a time: an SDK's files and layers take several gigabytes
            with tempfile.TemporaryDirectory(dir=work) as step:
                old = os.path.join(step, "old.oci")
                if not fetch(url, repository, digest, old):
                    print(f"::warning::can't fetch {digest}: no deltas from it")
                    continue
                used.append(digest)
                top = read_image(old)[1][-1]
                if top in seen:  # Flatpak can't tell the two apart, and has its deltas already
                    continue
                seen.add(top)
                pushed += [(*registry.blob(pathlib.Path(delta).read_bytes()), source, to)
                           for delta, source, to in make_deltas(old, new, os.environ["TAR_DIFF_DIR"], step)]
    if not pushed:
        print("no delta worth publishing")
        return 0
    manifest = delta_manifest(target, registry.blob(b"{}"), pushed)
    manifest["annotations"][SOURCES] = ",".join(used)
    digest, size = registry.manifest(manifest)
    registry.manifest(delta_index(target, digest, size), "_deltaindex")
    print(f"published {len(pushed)} deltas from {len(used)} earlier images for {name}@{target}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
