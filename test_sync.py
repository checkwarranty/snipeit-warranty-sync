#!/usr/bin/env python3
"""
Unit tests for Snipe-IT sync script.
Tests brand detection, date formatting, API mapping, and dry-run execution.
"""

import io
import json
import unittest
from unittest.mock import MagicMock, patch
import os
import sys
import urllib.error

# Ensure sync can be imported
sys.path.insert(0, os.path.dirname(__file__))

from sync import (
    detect_brand,
    format_iso_to_date,
    calculate_warranty_months,
    extract_snipe_date,
    SnipeItClient,
    CheckWarrantyClient,
    run_sync,
)
import argparse


class TestSnipeItSync(unittest.TestCase):

    def test_detect_brand_by_model(self):
        self.assertEqual(detect_brand("UNKNOWN123", "Dell Latitude 5420"), "dell")
        self.assertEqual(detect_brand("UNKNOWN123", "ThinkPad T14 Gen 2"), "lenovo")
        self.assertEqual(detect_brand("UNKNOWN123", "HP EliteBook 840 G8"), "hp")
        self.assertEqual(detect_brand("UNKNOWN123", "Hewlett-Packard ProBook"), "hp")
        self.assertEqual(detect_brand("UNKNOWN123", "MacBook Pro 16"), "apple")

    def test_detect_brand_avoids_substring_false_positives(self):
        # "Sharp Display" should not falsely match "hp"
        self.assertIsNone(detect_brand("UNKNOWN123", "Sharp Aquos Monitor"))

    def test_detect_brand_by_serial_syntax(self):
        self.assertEqual(detect_brand("8HG76F2"), "dell")  # 7-char alphanumeric
        self.assertEqual(detect_brand("PF4A1234"), "lenovo")  # 8-char alphanumeric
        self.assertEqual(detect_brand("5CG1234567"), "hp")  # 10-char HP prefix
        self.assertEqual(detect_brand("C02G12345678"), "apple")  # 12-char Apple prefix

    def test_format_iso_to_date(self):
        self.assertEqual(format_iso_to_date("2026-04-11T23:59:59.000Z"), "2026-04-11")
        self.assertEqual(format_iso_to_date("2024-12-01"), "2024-12-01")
        self.assertIsNone(format_iso_to_date(None))
        self.assertIsNone(format_iso_to_date("invalid-date"))

    def test_calculate_warranty_months(self):
        # 36 months (3 years)
        self.assertEqual(calculate_warranty_months("2023-01-01", "2026-01-01"), 36)
        # 12 months (1 year)
        self.assertEqual(calculate_warranty_months("2024-05-15", "2025-05-15"), 12)
        # 6 months
        self.assertEqual(calculate_warranty_months("2024-01-01", "2024-07-01"), 6)
        # Same date
        self.assertEqual(calculate_warranty_months("2024-01-01", "2024-01-01"), 0)
        # Invalid / missing dates
        self.assertIsNone(calculate_warranty_months(None, "2024-01-01"))
        self.assertIsNone(calculate_warranty_months("bad-date", "2024-01-01"))

    def test_extract_snipe_date(self):
        self.assertEqual(extract_snipe_date({"date": "2026-04-11"}), "2026-04-11")
        self.assertEqual(extract_snipe_date("2026-04-11"), "2026-04-11")
        self.assertIsNone(extract_snipe_date({"date": "  "}))
        self.assertIsNone(extract_snipe_date(None))
        self.assertIsNone(extract_snipe_date({}))

    def test_client_url_normalization(self):
        snipe = SnipeItClient("  https://assets.example.com/  ", "tok")
        self.assertEqual(snipe.base_url, "https://assets.example.com")
        cw = CheckWarrantyClient("https://checkwarranty.info/api/v1/ ", "key")
        self.assertEqual(cw.base_url, "https://checkwarranty.info/api/v1")

    @patch("sync.time.sleep")
    @patch("sync.CheckWarrantyClient._request")
    def test_checkwarranty_poll_early_exit_on_failure(self, mock_request, mock_sleep):
        mock_request.return_value = {"status": "failed", "error": "device_unreachable"}
        cw = CheckWarrantyClient("https://checkwarranty.info/api/v1", "key")
        res = cw._poll_batch_result("batch_xyz", max_retries=5)
        # Must exit on first try when status is failed, not loop 5 times
        self.assertEqual(mock_request.call_count, 1)
        self.assertEqual(res["status"], "failed")

    @patch("sync.SnipeItClient._request")
    def test_snipeit_get_assets_pagination(self, mock_request):
        # Simulate 2 pages of assets
        mock_request.side_effect = [
            {"rows": [{"id": 1, "serial": "PF4TEST1"}, {"id": 2, "serial": "PF4TEST2"}]},
            {"rows": [{"id": 3, "serial": "PF4TEST3"}]},
        ]

        client = SnipeItClient("https://assets.example.com", "token123")
        assets = client.get_hardware_assets(total_limit=3, page_size=2)

        self.assertEqual(len(assets), 3)
        self.assertEqual(assets[0]["serial"], "PF4TEST1")
        self.assertEqual(assets[2]["serial"], "PF4TEST3")
        self.assertEqual(mock_request.call_count, 2)

    @patch("sync.SnipeItClient._request")
    def test_snipeit_update_asset_handles_error_status(self, mock_request):
        client = SnipeItClient("https://assets.example.com", "token123")

        # HTTP 200 with error payload (Snipe-IT pattern)
        mock_request.return_value = {"status": "error", "messages": "Asset tag already exists"}
        success = client.update_asset(10, {"warranty_months": 12})
        self.assertFalse(success)

        # HTTP 200 with success
        mock_request.return_value = {"status": "success", "messages": "Asset updated"}
        success = client.update_asset(10, {"warranty_months": 12})
        self.assertTrue(success)

    @patch("sync.CheckWarrantyClient._request")
    def test_checkwarranty_lookup_success(self, mock_request):
        mock_request.return_value = {
            "status": "completed",
            "warranty": {
                "status": "active",
                "endDate": "2026-05-15T00:00:00.000Z",
                "details": {
                    "processor": "Intel Core i7-1260P",
                    "memory": "16GB DDR4",
                    "hardDrive": "512GB SSD"
                }
            }
        }

        cw = CheckWarrantyClient("https://checkwarranty.info/api/v1", "cw_live_test")
        result = cw.lookup_device("PF4TEST", "lenovo")

        self.assertIsNotNone(result)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["warranty"]["details"]["processor"], "Intel Core i7-1260P")

    @patch.dict(os.environ, {
        "SNIPEIT_URL": "https://assets.example.com",
        "SNIPEIT_API_TOKEN": "token123",
        "CHECKWARRANTY_API_KEY": "cw_live_123",
        "FIELD_CPU": "_snipeit_cpu_1",
        "FIELD_WARRANTY_EXPIRATION": "_snipeit_warranty_exp_5",
    })
    @patch("sync.SnipeItClient")
    @patch("sync.CheckWarrantyClient")
    def test_run_sync_execution(self, mock_cw_cls, mock_snipe_cls):
        mock_snipe = MagicMock()
        mock_snipe_cls.return_value = mock_snipe
        mock_snipe.get_hardware_assets.return_value = [
            {
                "id": 101,
                "serial": "8HG76F2",
                "model": {"name": "Dell Latitude 5420"},
                "warranty_expires": None,
                "purchase_date": None,
            }
        ]

        mock_cw = MagicMock()
        mock_cw_cls.return_value = mock_cw
        mock_cw.lookup_device.return_value = {
            "status": "completed",
            "warranty": {
                "startDate": "2023-01-01T00:00:00.000Z",
                "endDate": "2026-01-01T00:00:00.000Z",
                "details": {"processor": "Intel Core i5-1145G7"}
            }
        }
        mock_snipe.update_asset.return_value = True

        args = argparse.Namespace(dry_run=False, limit=10, brand=None, force=False, verbose=False)
        run_sync(args)

        mock_snipe.update_asset.assert_called_once()
        call_id, payload = mock_snipe.update_asset.call_args[0]
        self.assertEqual(call_id, 101)
        self.assertNotIn("purchase_date", payload)
        self.assertNotIn("warranty_months", payload)
        self.assertEqual(payload["_snipeit_warranty_exp_5"], "2026-01-01")
        self.assertEqual(payload["_snipeit_cpu_1"], "Intel Core i5-1145G7")

    def test_detect_brand_hpe_before_hp(self):
        self.assertEqual(detect_brand("2M2952039S", "HPE ProLiant ML30 Gen10", "Hewlett Packard Enterprise"), "hpe")
        self.assertEqual(detect_brand("XYZ1234567", "ProLiant DL380 Gen10"), "hpe")
        self.assertEqual(detect_brand("2M2952039S"), "hpe")
        self.assertEqual(detect_brand("5CG1234567", "HP EliteBook 840 G8"), "hp")

    def test_http_422_requires_product_number_and_batch_candidates(self):
        client = CheckWarrantyClient("https://checkwarranty.info/api/v1", "cw_test_key")
        body_422 = json.dumps({
            "status": 422,
            "error": "REQUIRES_PRODUCT_NUMBER",
            "candidateProducts": [
                {"productNumber": "P16927-S01", "productName": "HPE ML30 Gen10"},
                {"productNumber": "639829-005", "productName": "HP DL380G7"},
            ],
        }).encode("utf-8")
        err_422 = urllib.error.HTTPError(
            "https://checkwarranty.info/api/v1/devices/lookup", 422, "Unprocessable Entity", {}, io.BytesIO(body_422)
        )
        with patch("urllib.request.build_opener") as mock_opener:
            mock_opener.return_value.open.side_effect = err_422
            res = client.lookup_device("2M211100RR", "hpe")
        self.assertEqual(res["status"], "requires_product_number")
        self.assertEqual(len(res["candidateProducts"]), 2)
        self.assertEqual(res["candidateProducts"][0]["productNumber"], "P16927-S01")

        # Async batch failed item with candidateProducts
        batch_payload = {
            "status": "failed",
            "items": [{"candidateProducts": [{"productNumber": "77P01AV", "productName": "HP EliteBook"}]}],
        }
        with patch.object(client, "_request", return_value=batch_payload), patch("time.sleep"):
            res_batch = client._poll_batch_result("batch-1", max_retries=1)
        self.assertEqual(res_batch["status"], "requires_product_number")
        self.assertEqual(res_batch["candidateProducts"][0]["productNumber"], "77P01AV")

    @patch.dict(os.environ, {"SNIPEIT_URL": "https://snipe.local", "SNIPEIT_API_TOKEN": "tok", "CHECKWARRANTY_API_KEY": "cw_test_123"})
    @patch("checkwarranty_snipeit_sync.CheckWarrantyClient")
    @patch("checkwarranty_snipeit_sync.SnipeItClient")
    def test_run_sync_forwards_model_number_as_pn_and_handles_requires_pn(self, mock_snipe_cls, mock_cw_cls):
        mock_snipe = MagicMock()
        mock_snipe_cls.return_value = mock_snipe
        mock_snipe.get_hardware_assets.return_value = [
            {
                "id": 201,
                "serial": "2M2952039S",
                "model": {"name": "ProLiant ML30 Gen10", "model_number": "P06782-S01"},
                "manufacturer": {"name": "Hewlett Packard Enterprise"},
                "warranty_expires": None,
            },
            {
                "id": 202,
                "serial": "2M211100RR",
                "model": {"name": "ProLiant Server"},
                "manufacturer": {"name": "HPE"},
                "warranty_expires": None,
            },
        ]
        mock_cw = MagicMock()
        mock_cw_cls.return_value = mock_cw
        mock_cw.lookup_device.side_effect = [
            {"status": "not_found"},
            {
                "status": "requires_product_number",
                "candidateProducts": [{"productNumber": "P16927-S01", "productName": "HPE ML30 Gen10"}],
            },
        ]

        args = argparse.Namespace(dry_run=True, limit=10, brand=None, force=False, verbose=False, plan=False, state_file=None)
        run_sync(args)

        self.assertEqual(mock_cw.lookup_device.call_count, 2)
        first_call = mock_cw.lookup_device.call_args_list[0]
        self.assertEqual(first_call[0], ("2M2952039S", "hpe"))
        self.assertEqual(first_call[1], {"pn": "P06782-S01"})


if __name__ == "__main__":
    unittest.main()
