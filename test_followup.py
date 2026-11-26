import base64
import csv
import io
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import followup
from followup import classify_lead, classify_thread, discover_new, message_body


def text_part(text, mime_type="text/plain"):
    data = base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")
    return {"mimeType": mime_type, "body": {"data": data}}


class LeadClassificationTests(unittest.TestCase):
    def test_classifies_itb_copy_case_insensitively(self):
        body = "Hello Sam,\n\nPLEASE ACCEPT OUR ATTACHED PROPOSAL for this project."
        self.assertEqual(classify_lead(body), "itb")

    def test_classifies_both_new_lead_templates(self):
        template_a = "We tracked down the ongoing build and want a competitive bid."
        template_b = "Could you send the architectural floor plans or square footage?"
        self.assertEqual(classify_lead(template_a), "new_lead")
        self.assertEqual(classify_lead(template_b), "new_lead")

    def test_leaves_unknown_or_conflicting_body_unclassified(self):
        self.assertEqual(classify_lead("Hello, just checking in."), "")
        self.assertEqual(
            classify_lead("Please accept our attached proposal. We came across the build."),
            "",
        )

    def test_extracts_plain_text_from_nested_multipart_body(self):
        message = {
            "payload": {
                "mimeType": "multipart/alternative",
                "parts": [
                    {"mimeType": "text/plain", "body": {}},
                    {
                        "mimeType": "multipart/alternative",
                        "parts": [text_part("Please accept our attached proposal.")],
                    },
                ],
            }
        }
        self.assertEqual(
            message_body(message), "Please accept our attached proposal."
        )

    def test_uses_html_body_when_plain_text_is_unavailable(self):
        message = {
            "payload": text_part(
                "<p>We came across the project build.</p>", "text/html"
            )
        }
        self.assertIn("We came across the project build.", message_body(message))

    def test_classifies_from_first_thread_message_only(self):
        class Request:
            def execute(self):
                return {
                    "messages": [
                        {"payload": text_part("Please accept our attached proposal.")},
                        {"payload": text_part("We came across the project build.")},
                    ]
                }

        class Threads:
            def get(self, **kwargs):
                self.kwargs = kwargs
                return Request()

        class Users:
            def __init__(self):
                self.thread_resource = Threads()

            def threads(self):
                return self.thread_resource

        class Service:
            def __init__(self):
                self.user_resource = Users()

            def users(self):
                return self.user_resource

        service = Service()
        self.assertEqual(classify_thread(service, "thread-id"), "itb")
        self.assertEqual(service.users().thread_resource.kwargs["format"], "full")

    def test_discovery_saves_type_from_original_sent_body(self):
        account = "sender@example.com"
        original = {
            "payload": {
                "headers": [
                    {"name": "From", "value": f"Sender <{account}>"},
                    {"name": "To", "value": "Recipient <recipient@example.com>"},
                    {"name": "Subject", "value": "Final Cleaning Proposal for - Sample"},
                ],
                **text_part("We tracked down the ongoing build for Sample."),
            },
            "threadId": "thread-id",
            "internalDate": "1790000000000",
        }

        class Request:
            def __init__(self, response):
                self.response = response

            def execute(self):
                return self.response

        class Messages:
            def list(self, **kwargs):
                return Request({"messages": [{"threadId": "thread-id"}]})

        class Threads:
            def get(self, **kwargs):
                return Request({"messages": [original]})

        class Users:
            def messages(self):
                return Messages()

            def threads(self):
                return Threads()

        class Service:
            def users(self):
                return Users()

        rows = []
        self.assertEqual(discover_new(Service(), rows, account), 1)
        self.assertEqual(rows[0]["lead_type"], "new_lead")


class GoogleSheetStorageTests(unittest.TestCase):
    def test_creates_and_persists_sheet_configuration(self):
        service = Mock()
        service.spreadsheets.return_value.create.return_value.execute.return_value = {
            "spreadsheetId": "sheet-id",
            "spreadsheetUrl": "https://docs.google.com/spreadsheets/d/sheet-id",
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            config_path = os.path.join(temp_dir, "sheet_config.json")
            with patch.object(followup, "SHEET_CONFIG_FILE", config_path):
                spreadsheet_id, created = followup.get_spreadsheet(service, create=True)
                self.assertEqual(spreadsheet_id, "sheet-id")
                self.assertTrue(created)
                with open(config_path, encoding="utf-8") as file:
                    self.assertEqual(json.load(file)["spreadsheet_id"], "sheet-id")

    def test_reads_rows_and_pads_omitted_trailing_cells(self):
        service = Mock()
        service.spreadsheets.return_value.values.return_value.get.return_value.execute.return_value = {
            "values": [
                followup.TRACKER_COLUMNS,
                ["account@example.com", "thread-1", "person@example.com"],
            ]
        }
        rows = followup.load_rows(service, "sheet-id")
        self.assertEqual(rows[0]["account"], "account@example.com")
        self.assertEqual(rows[0]["thread_id"], "thread-1")
        self.assertEqual(rows[0]["status"], "")

    def test_writes_header_and_tracker_rows_to_sheet(self):
        service = Mock()
        row = {column: "" for column in followup.TRACKER_COLUMNS}
        row.update(account="account@example.com", thread_id="thread-1")
        followup.save_rows(service, "sheet-id", [row])
        request = service.spreadsheets.return_value.values.return_value.update
        self.assertEqual(request.call_args.kwargs["spreadsheetId"], "sheet-id")
        self.assertEqual(
            request.call_args.kwargs["body"]["values"],
            [followup.TRACKER_COLUMNS, [row[column] for column in followup.TRACKER_COLUMNS]],
        )


class TrackerFallbackTests(unittest.TestCase):
    def test_unlinked_sheet_uses_and_saves_csv(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            csv_path = os.path.join(temp_dir, "followups.csv")
            sheet_config_path = os.path.join(temp_dir, "missing-sheet-config.json")
            with patch.object(followup, "LEGACY_CSV_FILE", csv_path), \
                    patch.object(followup, "SHEET_CONFIG_FILE", sheet_config_path), \
                    patch.object(followup, "ACCOUNTS", {"sender@example.com": "Sender"}), \
                    patch.object(
                        followup,
                        "get_service",
                        return_value=(object(), None, "sender@example.com"),
                    ) as get_service, \
                    patch.object(followup, "process_account", return_value=0), \
                    patch.object(sys, "argv", ["followup.py"]):
                followup.main()

            self.assertFalse(get_service.call_args.kwargs["use_sheets"])
            self.assertTrue(os.path.exists(csv_path))
            with open(csv_path, newline="", encoding="utf-8") as file:
                self.assertEqual(next(csv.reader(file)), followup.TRACKER_COLUMNS)


class QuietProcessingTests(unittest.TestCase):
    def test_quiet_account_processing_does_not_write_account_details(self):
        output = io.StringIO()
        with patch.object(followup, "discover_new", return_value=0), \
                patch("sys.stdout", output):
            followup.process_account(
                "private@example.com", [], False, object(), "private@example.com",
                quiet=True,
            )
        self.assertEqual(output.getvalue(), "")


class AuthorizationCommandTests(unittest.TestCase):
    def test_authorize_command_forces_interactive_reauthorization_without_processing(self):
        with patch.object(followup, "get_service") as get_service, \
                patch.object(followup, "SHEET_CONFIG_FILE", "missing-sheet-config.json"), \
                patch.object(sys, "argv", ["followup.py", "--authorize", "person@example.com"]):
            followup.main()
        get_service.assert_called_once_with(
            "person@example.com", use_sheets=False, force_reauth=True
        )


if __name__ == "__main__":
    unittest.main()
