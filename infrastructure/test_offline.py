"""Offline SAM configuration and deployment ZIP guard checks."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import package_lambda as packager

RESOURCES = json.loads(Path(__file__).with_name("template.json").read_text())["Resources"]


class TemplateTests(unittest.TestCase):
    def test_runtime_and_trusted_routes(self):
        api = RESOURCES["PlannerApi"]["Properties"]
        planner = RESOURCES["PlannerFunction"]["Properties"]
        self.assertEqual(
            (planner["Runtime"], planner["Architectures"], planner["MemorySize"], planner["Timeout"]),
            ("python3.13", ["x86_64"], 1769, 20),
        )
        self.assertEqual(planner["Handler"], "backend.lambda_handler.handler")
        self.assertEqual(set(planner["CodeUri"]), {"Bucket", "Key"})
        env = planner["Environment"]["Variables"]
        self.assertEqual(env["SHAADISYNC_ENV"], "cloud")
        self.assertEqual(api["Auth"]["DefaultAuthorizer"], "PlannerJwt")
        self.assertEqual(api["CorsConfiguration"]["AllowOrigins"], [{"Ref": "FrontendOrigin"}])
        self.assertIn("ETag", api["CorsConfiguration"]["ExposeHeaders"])
        self.assertEqual(len(planner["Events"]), 10)
        for event in planner["Events"].values():
            props = event["Properties"]
            self.assertEqual(event["Type"], "HttpApi")
            self.assertEqual(props["ApiId"], {"Ref": "PlannerApi"})
            self.assertEqual((props["PayloadFormatVersion"], props["TimeoutInMillis"]), ("2.0", 24000))
            self.assertNotIn("Auth", props)
            self.assertNotIn("{proxy+}", props["Path"])
        self.assertIn("RouteSettings", planner["Events"]["GenerateCandidate"]["Properties"])

    def test_identity_storage_and_role_configuration(self):
        pool = RESOURCES["UserPool"]["Properties"]
        client = RESOURCES["UserPoolClient"]["Properties"]
        self.assertEqual(pool["UserPoolTier"], "LITE")
        self.assertTrue(pool["AdminCreateUserConfig"]["AllowAdminCreateUserOnly"])
        self.assertFalse(client["GenerateSecret"])
        self.assertEqual(client["AllowedOAuthFlows"], ["code"])
        self.assertEqual(client["CallbackURLs"], client["LogoutURLs"])
        self.assertEqual(RESOURCES["UserPoolDomain"]["Properties"]["ManagedLoginVersion"], 1)
        self.assertEqual(
            RESOURCES["WeddingTable"]["Properties"]["TimeToLiveSpecification"],
            {"AttributeName": "expiresAt", "Enabled": True},
        )
        statement = RESOURCES["ExecutionRole"]["Properties"]["Policies"][0]["PolicyDocument"]["Statement"]
        for permission in statement[:2]:
            self.assertEqual(permission["Resource"], {"Fn::GetAtt": ["WeddingTable", "Arn"]})
        self.assertEqual(
            statement[1]["Condition"]["StringEquals"]["dynamodb:EnclosingOperation"], "TransactWriteItems",
        )
        self.assertEqual(statement[2]["Action"], ["logs:CreateLogStream", "logs:PutLogEvents"])
        for group in ("LambdaLogGroup", "GatewayLogGroup"):
            self.assertEqual(RESOURCES[group]["Properties"]["RetentionInDays"], 3)


class PackageTests(unittest.TestCase):
    def fixture(self, directory: str, *, handler: bool = True, native: bool = True) -> Path:
        output = Path(directory) / "lambda.zip"
        with ZipFile(output, "w") as archive:
            for name in packager.RUNTIME_FILES:
                archive.writestr(name, b"")
            if handler:
                archive.writestr(packager.HANDLER, b"")
            header = b"\x7fELF\x02\x01" + bytes(12) + b"\x3e\x00"
            archive.writestr("ortools/native.so", header if native else b"windows binary")
        return output

    def test_size_and_transport_guards(self):
        with tempfile.TemporaryDirectory() as directory:
            output = self.fixture(directory)
            self.assertEqual(packager.inspect_package(output)["deployment_transport"], "direct_or_s3")
            with patch.object(packager, "DIRECT_LIMIT", 1):
                self.assertEqual(packager.inspect_package(output)["deployment_transport"], "s3")
            with patch.object(packager, "EXTRACTED_LIMIT", 1):
                with self.assertRaisesRegex(ValueError, "extracted ZIP exceeds"):
                    packager.inspect_package(output)

    def test_reject_missing_handler_and_native_mismatch(self):
        with tempfile.TemporaryDirectory() as directory:
            output = self.fixture(directory, handler=False)
            self.assertTrue(packager.inspect_package(output, provisional=True)["provisional"])
            with self.assertRaisesRegex(ValueError, "missing runtime files"):
                packager.inspect_package(output)
            output = self.fixture(directory, native=False)
            with self.assertRaisesRegex(ValueError, "invalid Linux x86-64 ELF"):
                packager.inspect_package(output)
