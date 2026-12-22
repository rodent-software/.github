#!/usr/bin/env python3
"""Download upstream LFS objects referenced by a new commit range.

GitHub's pre-receive hook requires every LFS pointer in a new reference's
history to have its object on GitHub LFS, including objects from pointer
versions that were later replaced on the branch. This script walks every blob
introduced by the commit range, reads the LFS pointers, and downloads the
missing objects into .git/lfs/objects using the upstream forge's public LFS batch endpoint.
"""

import argparse
import concurrent.futures
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import urllib.request

POINTER_HEADER = b"version https://git-lfs.github.com/spec/v1\n"
OID_RE = re.compile(rb"^oid sha256:([0-9a-f]{64})$", re.M)
SIZE_RE = re.compile(rb"^size (\d+)$", re.M)
BATCH_SIZE = 100
DOWNLOAD_WORKERS = 8


def git(*args):
    return subprocess.run(
        ["git", *args],
        check=True,
        stdout=subprocess.PIPE,
    ).stdout


def objects_in_range(old, new):
    revision = f"{old}..{new}" if old else new
    listing = git("rev-list", "--objects", revision)
    hashes = []
    for line in listing.splitlines():
        if line:
            hashes.append(line.split(b" ", 1)[0].decode())
    if not hashes:
        return {}

    check = subprocess.run(
        ["git", "cat-file", "--batch-check=%(objectname) %(objecttype) %(objectsize)"],
        input=("\n".join(hashes) + "\n").encode(),
        check=True,
        stdout=subprocess.PIPE,
    ).stdout
    candidates = []
    for line in check.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[1] == b"blob" and int(parts[2]) < 2048:
            candidates.append(parts[0].decode())
    if not candidates:
        return {}

    batch = subprocess.run(
        ["git", "cat-file", "--batch"],
        input=("\n".join(candidates) + "\n").encode(),
        check=True,
        stdout=subprocess.PIPE,
    ).stdout
    objects = {}
    i = 0
    length = len(batch)
    while i < length:
        newline = batch.find(b"\n", i)
        if newline < 0:
            break
        header = batch[i:newline].split()
        i = newline + 1
        if len(header) < 3 or header[1] != b"blob":
            continue
        size = int(header[2])
        data = batch[i : i + size]
        i += size + 1
        if not data.startswith(POINTER_HEADER):
            continue
        oid_match = OID_RE.search(data)
        size_match = SIZE_RE.search(data)
        if not oid_match or not size_match:
            raise SystemExit(f"malformed LFS pointer object {header[0].decode()}")
        objects[oid_match.group(1).decode()] = int(size_match.group(1))
    return objects


def local_object_path(objects_dir, oid):
    return objects_dir / oid[:2] / oid[2:4] / oid


def request_batch(endpoint, objects):
    body = {
        "operation": "download",
        "transfers": ["basic"],
        "objects": [{"oid": oid, "size": size} for oid, size in objects],
    }
    request = urllib.request.Request(
        endpoint.rstrip("/") + "/objects/batch",
        data=json.dumps(body).encode(),
        headers={
            "Accept": "application/vnd.git-lfs+json",
            "Content-Type": "application/vnd.git-lfs+json",
            "User-Agent": "forge-github-mirror",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def download_one(item):
    oid, size, href, destination = item
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".partial")
    digest = hashlib.sha256()
    total = 0
    request = urllib.request.Request(
        href,
        headers={"User-Agent": "forge-github-mirror"},
    )
    with urllib.request.urlopen(request, timeout=300) as response, open(temporary, "wb") as output:
        while True:
            chunk = response.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
            total += len(chunk)
            output.write(chunk)
    if total != size or digest.hexdigest() != oid:
        temporary.unlink(missing_ok=True)
        raise SystemExit(
            f"downloaded object {oid} did not match (got {total} bytes, {digest.hexdigest()})"
        )
    os.replace(temporary, destination)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--old", default="")
    parser.add_argument("--new", required=True)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--objects-dir", default=".git/lfs/objects")
    args = parser.parse_args()

    objects = objects_in_range(args.old, args.new)
    objects_dir = pathlib.Path(args.objects_dir)
    missing = {
        oid: size
        for oid, size in objects.items()
        if not local_object_path(objects_dir, oid).exists()
    }
    if not missing:
        print(f"no new LFS objects for {args.new}")
        return

    downloads = []
    items = sorted(missing.items())
    for start in range(0, len(items), BATCH_SIZE):
        batch = items[start : start + BATCH_SIZE]
        response = request_batch(args.endpoint, batch)
        for entry in response.get("objects", []):
            oid = entry.get("oid")
            if "error" in entry:
                raise SystemExit(f"upstream LFS error for {oid}: {entry['error']}")
            action = entry.get("actions", {}).get("download")
            if not action or "href" not in action:
                raise SystemExit(f"upstream LFS gave no download action for {oid}")
            size = missing[oid]
            downloads.append(
                (oid, size, action["href"], local_object_path(objects_dir, oid))
            )

    with concurrent.futures.ThreadPoolExecutor(max_workers=DOWNLOAD_WORKERS) as executor:
        list(executor.map(download_one, downloads))

    print(
        f"downloaded {len(downloads)} LFS objects for {args.new} "
        f"({sum(missing.values()) / 1048576:.1f} MiB)"
    )


if __name__ == "__main__":
    main()
