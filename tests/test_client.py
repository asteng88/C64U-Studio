import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from c64u_studio.client import (
    KERNAL_KEYBUF_ADDR,
    KERNAL_KEYBUF_LEN_ADDR,
    C64UClient,
    C64UClientError,
    encode_petscii_keys,
)
from c64u_studio.server import MCPServerHandler, create_tool_definitions, parse_address


class TestClient(unittest.TestCase):
    def test_client_init(self):
        client = C64UClient(host="192.168.1.100", port=8080, password="secret")
        self.assertEqual(client.base_url, "http://192.168.1.100:8080/v1")
        self.assertEqual(client._headers(), {"X-Password": "secret"})

    def test_parse_address(self):
        self.assertEqual(parse_address("$0400"), 0x0400)
        self.assertEqual(parse_address("0xD020"), 0xD020)
        self.assertEqual(parse_address("1024"), 1024)
        self.assertEqual(parse_address("d800"), 0xD800)

    @patch("c64u_studio.client.httpx.Client")
    def test_play_sid_uploads_binary_attachment_and_subtune(self, client_class):
        response = Mock()
        response.content = b'{"errors": []}'
        response.json.return_value = {"errors": []}
        client_class.return_value.__enter__.return_value.post.return_value = response

        with TemporaryDirectory() as temp_dir:
            sid_path = Path(temp_dir) / "test tune.sid"
            sid_path.write_bytes(b"PSID payload")
            result = C64UClient(host="c64u.test", password="secret").play_sid(sid_path, song=2)

        response.raise_for_status.assert_called_once_with()
        post = client_class.return_value.__enter__.return_value.post
        post.assert_called_once()
        url = post.call_args.args[0]
        kwargs = post.call_args.kwargs
        self.assertEqual(url, "http://c64u.test:80/v1/runners:sidplay")
        self.assertEqual(kwargs["content"], b"PSID payload")
        self.assertEqual(kwargs["params"], {"songnr": "2"})
        self.assertEqual(kwargs["headers"]["X-Password"], "secret")
        self.assertEqual(
            kwargs["headers"]["Content-Disposition"],
            'attachment; filename="test tune.sid"',
        )
        self.assertEqual(result["bytes_sent"], len(b"PSID payload"))

    @patch("c64u_studio.client.httpx.Client")
    def test_play_sid_surfaces_firmware_errors(self, client_class):
        response = Mock()
        response.content = b'{"errors": ["invalid SID"]}'
        response.json.return_value = {"errors": ["invalid SID"]}
        client_class.return_value.__enter__.return_value.post.return_value = response

        with self.assertRaisesRegex(C64UClientError, "invalid SID"):
            C64UClient(host="c64u.test").play_sid(b"bad")

    def test_play_sid_rejects_invalid_subtune(self):
        with self.assertRaisesRegex(ValueError, "1 or greater"):
            C64UClient(host="c64u.test").play_sid(b"PSID", song=0)

    def test_mcp_sid_tool_is_exposed_and_dispatched(self):
        definitions = create_tool_definitions()
        tool_names = {tool["name"] for tool in definitions}
        self.assertIn("c64_play_sid", tool_names)
        self.assertIn("c64_compile_sid", tool_names)

        fake_client = Mock()
        fake_client.play_sid.return_value = {"errors": []}
        with TemporaryDirectory() as temp_dir:
            sid_path = Path(temp_dir) / "music.sid"
            sid_path.write_bytes(b"PSID")
            result = MCPServerHandler(client=fake_client).execute_tool(
                "c64_play_sid",
                {"sid_path": str(sid_path), "song": 3},
            )

        fake_client.play_sid.assert_called_once_with(sid_path, song=3)
        self.assertIn("subtune 3", result)

    def test_encode_petscii_keys_handles_case_escapes_and_tokens(self):
        self.assertEqual(encode_petscii_keys('print "hello 64u"\r'), b'PRINT "HELLO 64U"\r')
        self.assertEqual(encode_petscii_keys(r'PRINT "HI"\r'), b'PRINT "HI"\r')
        self.assertEqual(encode_petscii_keys("{CLR}RUN{RETURN}"), bytes([0x93]) + b"RUN\r")

    def test_send_keys_injects_kernal_dma_in_10_byte_chunks(self):
        client = C64UClient(host="c64u.test")
        writes = []

        def _fake_write(addr, data):
            writes.append((addr, bytes(data)))
            return {"status": "success"}

        with patch.object(client, "read_memory", return_value=b"\x00"), patch.object(
            client, "write_memory", side_effect=_fake_write
        ):
            res = client.send_keys('PRINT "HELLO 64U"\r', delay_ms=1)

        self.assertEqual(res["status"], "keys_sent")
        self.assertEqual(res["method"], "kernal_dma")
        self.assertEqual(res["chunks"], 2)
        self.assertEqual(res["bytes_sent"], 18)
        self.assertEqual(
            writes,
            [
                (KERNAL_KEYBUF_ADDR, b'PRINT "HEL'),
                (KERNAL_KEYBUF_LEN_ADDR, b"\x0a"),
                (KERNAL_KEYBUF_ADDR, b'LO 64U"\r'),
                (KERNAL_KEYBUF_LEN_ADDR, b"\x08"),
            ],
        )

    def test_get_info_retries_transient_timeout_and_falls_back_to_v1_version(self):
        import httpx

        client = C64UClient(host="c64u.local", timeout=2.0)
        calls = []

        def _fake_get(url, headers=None):
            calls.append(url)
            if len(calls) == 1:
                raise httpx.ConnectTimeout("mDNS warmup timeout")
            resp = Mock()
            if url.endswith("/info"):
                resp.status_code = 404
                resp.content = b""
                return resp
            resp.status_code = 200
            resp.content = b'{"version": "1.2.1", "errors": []}'
            resp.json.return_value = {"version": "1.2.1", "errors": []}
            return resp

        fake_http = Mock()
        fake_http.__enter__ = Mock(return_value=fake_http)
        fake_http.__exit__ = Mock(return_value=None)
        fake_http.get.side_effect = _fake_get

        with patch.object(client, "_new_http_client", return_value=fake_http), patch("c64u_studio.client.time.sleep"):
            info = client.get_info()

        self.assertEqual(info["version"], "1.2.1")
        self.assertEqual(
            calls,
            [
                "http://c64u.local:80/v1/info",
                "http://c64u.local:80/v1/info",
                "http://c64u.local:80/v1/version",
            ],
        )

    def test_get_info_distinguishes_auth_403_and_handles_plain_text_200(self):
        client = C64UClient(host="192.168.1.64")

        # 1. HTTP 403 surfaces clear authentication guidance (no blind retries)
        resp_403 = Mock(status_code=403, content=b"Forbidden")
        fake_http = Mock()
        fake_http.__enter__ = Mock(return_value=fake_http)
        fake_http.__exit__ = Mock(return_value=None)
        fake_http.get.return_value = resp_403
        with patch.object(client, "_new_http_client", return_value=fake_http):
            with self.assertRaisesRegex(C64UClientError, "Authentication required"):
                client.get_info()
        self.assertEqual(fake_http.get.call_count, 1)

        # 2. HTTP 200 with non-JSON text still reports device online
        resp_txt = Mock(status_code=200, content=b"C64 Ultimate 1.2.1", text="C64 Ultimate 1.2.1")
        resp_txt.json.side_effect = ValueError("not json")
        fake_http.get.return_value = resp_txt
        with patch.object(client, "_new_http_client", return_value=fake_http):
            info = client.get_info()
        self.assertEqual(info["version"], "C64 Ultimate 1.2.1")

    def test_new_http_client_disables_proxy_and_sets_connection_close(self):
        client = C64UClient(host="192.168.1.64", timeout=3.5)
        http_client = client._new_http_client()
        try:
            self.assertEqual(http_client.headers.get("connection"), "close")
            self.assertFalse(http_client._trust_env)
        finally:
            http_client.close()



if __name__ == "__main__":
    unittest.main()
