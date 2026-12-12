"""One-time R2 bucket setup: browser CORS for direct uploads + cleanup of abandoned uploads.

Needs a token with Admin Read & Write (the app's own token is Object Read & Write
only, which can't change bucket settings). Or set the same rules in the dashboard:
R2 -> bucket -> Settings -> CORS Policy / Object lifecycle rules.

Run from api/ so it uses the API's settings and dependencies:
    cd api && uv run python ../scripts/r2_setup.py https://your-app.vercel.app http://localhost:3000
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))

from app.config import get_settings  # noqa: E402
from app.storage import R2Storage  # noqa: E402


def main(origins: list[str]) -> None:
    s = get_settings()
    r2 = R2Storage(s.r2_account_id, s.r2_access_key_id, s.r2_secret_access_key, s.r2_bucket)

    # Only our app may PUT parts / GET files from a browser. The browser never needs
    # the ETag header: the API lists parts itself when completing an upload.
    r2.s3.put_bucket_cors(
        Bucket=r2.bucket,
        CORSConfiguration={
            "CORSRules": [
                {
                    "AllowedOrigins": origins,
                    "AllowedMethods": ["PUT", "GET", "HEAD"],
                    "AllowedHeaders": ["content-type"],
                    "MaxAgeSeconds": 3600,
                }
            ]
        },
    )

    # Abandoned multipart uploads are removed after a day.
    r2.s3.put_bucket_lifecycle_configuration(
        Bucket=r2.bucket,
        LifecycleConfiguration={
            "Rules": [
                {
                    "ID": "abort-incomplete-multipart",
                    "Status": "Enabled",
                    "Filter": {"Prefix": ""},
                    "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 1},
                }
            ]
        },
    )
    print(f"CORS set for {origins}; incomplete uploads expire after 1 day.")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1:])
