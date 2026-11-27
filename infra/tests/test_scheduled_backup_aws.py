import json
import os
import sys
import unittest
from unittest.mock import patch

import test_scheduled_backup as existing


class AwsScheduledBackupTests(unittest.TestCase):
    def test_aws_round_trip_uses_role_without_custom_endpoint_or_acl(self):
        fixture = existing.ScheduledBackupTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)

        for name in ("backup_storage_access_key", "backup_storage_secret_key"):
            (fixture.secrets / name).unlink()

        aws_calls = []

        def capture(args, **kwargs):
            if args[0] == "aws":
                aws_calls.append((args, kwargs["env"]))
            return fixture.fake_command(args, **kwargs)

        pipeline = existing.scheduled.pipeline

        def run_aws(directory, output, secrets):
            return pipeline(
                directory,
                output,
                secrets,
                bucket="example-backups",
                region="ap-northeast-2",
            )

        with (
            patch.object(existing.scheduled, "pipeline", side_effect=run_aws),
            patch.dict(
                os.environ,
                {
                    "AWS_ACCESS_KEY_ID": "inherited",
                    "AWS_SESSION_TOKEN": "inherited",
                    "AWS_PROFILE": "other",
                    "AWS_ENDPOINT_URL": "https://example.invalid",
                    "BOTO_CONFIG": "/tmp/legacy-boto.cfg",
                    "AWS_EC2_METADATA_DISABLED": "true",
                },
            ),
        ):
            self.assertEqual(fixture.run_pipeline(command=capture), 0)

        self.assertEqual(
            [args[4] for args, _ in aws_calls], ["put-object", "get-object"]
        )
        for args, env in aws_calls:
            self.assertEqual(args[:4], ["aws", "--region", "ap-northeast-2", "s3api"])
            self.assertEqual(args[args.index("--bucket") + 1], "example-backups")
            self.assertNotIn("--endpoint-url", args)
            self.assertNotIn("--acl", args)
            self.assertEqual(env["BOTO_CONFIG"], "/dev/null")
            self.assertEqual(env["AWS_CONFIG_FILE"], "/dev/null")
            self.assertEqual(env["AWS_SHARED_CREDENTIALS_FILE"], "/dev/null")
            self.assertNotIn("AWS_ACCESS_KEY_ID", env)
            self.assertNotIn("AWS_SESSION_TOKEN", env)
            self.assertNotIn("AWS_PROFILE", env)
            self.assertNotIn("AWS_ENDPOINT_URL", env)
            self.assertNotIn("AWS_EC2_METADATA_DISABLED", env)

        status = json.loads((fixture.output / "last-success.json").read_text())
        self.assertEqual(status["bucket"], "example-backups")
        self.assertEqual(status["status"], "success")

    def test_region_is_required_when_bucket_is_given(self):
        with (
            patch.object(
                sys, "argv", ["scheduled_backup", "--bucket", "example-backups"]
            ),
            self.assertRaises(SystemExit) as error,
        ):
            existing.scheduled.main()
        self.assertEqual(error.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
