import argparse
import gzip
import hashlib
import logging
import os
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

logger = logging.getLogger(__name__)
PREFIX = "adsieve/"
RETENTION_DAYS = 30


def export_database(client: httpx.Client, destination: Path) -> None:
    account, database = os.environ["CLOUDFLARE_ACCOUNT_ID"], os.environ["D1_DATABASE_ID"]
    url = f"https://api.cloudflare.com/client/v4/accounts/{account}/d1/database/{database}/export"
    headers = {"Authorization": "Bearer " + os.environ["CLOUDFLARE_API_TOKEN"]}
    payload = {"output_format": "polling"}
    deadline = time.monotonic() + 1800
    while time.monotonic() < deadline:
        response = client.post(url, headers=headers, json=payload)
        response.raise_for_status()
        body = response.json()
        if not body["success"]:
            raise RuntimeError("D1 export failed")
        result = body["result"]
        if result.get("status") == "error":
            raise RuntimeError("D1 export failed")
        if result.get("status") == "complete":
            with client.stream("GET", result["result"]["signed_url"]) as download:
                if download.status_code != 200:
                    raise RuntimeError(
                        f"D1 export download failed with HTTP {download.status_code}"
                    )
                with gzip.open(destination, "wb") as output:
                    for chunk in download.iter_bytes():
                        output.write(chunk)
            return
        if not result.get("at_bookmark"):
            raise RuntimeError("D1 export returned no bookmark or download")
        payload = {"output_format": "polling", "current_bookmark": result["at_bookmark"]}
        time.sleep(5)
    raise TimeoutError("D1 export did not complete within 1800 seconds")


def validate_bucket(bucket: dict[str, Any]) -> None:
    if bucket["bucketType"] != "allPrivate":
        raise ValueError("The backup bucket must be private")
    matches = [r for r in bucket["lifecycleRules"] if PREFIX.startswith(r["fileNamePrefix"])]
    rule: dict[str, Any] = max(matches, key=lambda r: len(r["fileNamePrefix"]), default={})
    hide, delete = rule.get("daysFromUploadingToHiding"), rule.get("daysFromHidingToDeleting")
    if hide is None or delete is None or hide + delete > RETENTION_DAYS:
        raise ValueError("The backup prefix needs an upload-age lifecycle of at most 30 days")
    lock = bucket.get("fileLockConfiguration", {})
    if not lock.get("isClientAuthorizedToRead") or lock.get("value") is None:
        logger.warning(
            "The backup key cannot read the bucket's object-lock setting; "
            "default retention is not checked"
        )
        return
    if lock["value"]["defaultRetention"]["mode"]:
        raise ValueError("Default object retention would prevent backup expiry")


def upload_backup(client: httpx.Client, source: Path, now: datetime) -> None:
    auth = client.get(
        "https://api.backblazeb2.com/b2api/v4/b2_authorize_account",
        auth=(os.environ["B2_APPLICATION_KEY_ID"], os.environ["B2_APPLICATION_KEY"]),
    )
    auth.raise_for_status()
    account = auth.json()
    api = account["apiInfo"]["storageApi"]["apiUrl"]
    token = account["authorizationToken"]
    bucket_id = os.environ["B2_BUCKET_ID"]

    def call(method: str, data: dict[str, Any]) -> dict[str, Any]:
        result = client.post(
            f"{api}/b2api/v4/{method}", headers={"Authorization": token}, json=data
        )
        result.raise_for_status()
        answer: dict[str, Any] = result.json()
        return answer

    buckets = call("b2_list_buckets", {"accountId": account["accountId"], "bucketId": bucket_id})[
        "buckets"
    ]
    if len(buckets) != 1:
        raise ValueError("The configured backup bucket was not found")
    validate_bucket(buckets[0])
    upload = call("b2_get_upload_url", {"bucketId": bucket_id})
    with source.open("rb") as content:
        digest = hashlib.file_digest(content, "sha1").hexdigest()
        content.seek(0)
        response = client.post(
            upload["uploadUrl"],
            headers={
                "Authorization": upload["authorizationToken"],
                "X-Bz-File-Name": quote(PREFIX + now.strftime("%Y%m%dT%H%M%S%fZ.sql.gz"), safe="/"),
                "X-Bz-Content-Sha1": digest,
                "Content-Type": "application/gzip",
                "Content-Length": str(source.stat().st_size),
                "X-Bz-Server-Side-Encryption": "AES256",
            },
            content=content,
        )
    response.raise_for_status()
    if response.json()["contentSha1"] != digest:
        raise ValueError("Backup upload checksum does not match")
    cutoff = int((now - timedelta(days=RETENTION_DAYS)).timestamp() * 1000)
    page: dict[str, Any] = {"bucketId": bucket_id, "prefix": PREFIX, "maxFileCount": 1000}
    while True:
        versions = call("b2_list_file_versions", page)
        for version in versions["files"]:
            if version["uploadTimestamp"] <= cutoff:
                call(
                    "b2_delete_file_version",
                    {"fileName": version["fileName"], "fileId": version["fileId"]},
                )
        if versions.get("nextFileName") is None:
            break
        page.update(startFileName=versions["nextFileName"], startFileId=versions["nextFileId"])


def main() -> None:
    argparse.ArgumentParser(
        description="Export D1 to a private B2 bucket and expire old backups."
    ).parse_args()
    with tempfile.TemporaryDirectory() as scratch, httpx.Client(timeout=120) as client:
        path = Path(scratch) / "backup.sql.gz"
        export_database(client, path)
        upload_backup(client, path, datetime.now(UTC))
    print("Database backup uploaded and expired versions removed.")


if __name__ == "__main__":
    main()
