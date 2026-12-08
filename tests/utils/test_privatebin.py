import base64
import json
import zlib
from unittest.mock import MagicMock, patch

from app.utils.privatebin import _build_paste_payload, upload_to_privatebin

FAKE_SERVER = "https://logs.example.com"


class TestBuildPastePayload:
    """Tests for the internal encryption + payload construction."""

    def test_ciphertext_decrypts_correctly(self) -> None:
        """Round-trip: encrypt then decrypt to verify correctness."""
        import base58
        from Cryptodome.Cipher import AES
        from Cryptodome.Hash import HMAC, SHA256
        from Cryptodome.Protocol.KDF import PBKDF2

        plaintext = "test log content\nline 2\n"
        payload, paste_url_key = _build_paste_payload(plaintext)

        paste_key = base58.b58decode(paste_url_key)
        adata = payload["adata"]
        crypto_params = adata[0]

        iv = base64.b64decode(crypto_params[0])
        kdf_salt = base64.b64decode(crypto_params[1])

        def _hmac_sha256(password: bytes, salt: bytes) -> bytes:
            return HMAC.new(password, salt, SHA256).digest()

        key = PBKDF2(
            paste_key,  # type: ignore[arg-type]
            kdf_salt,
            dkLen=32,
            count=100000,
            prf=_hmac_sha256,  # type: ignore[arg-type]
        )

        ct_raw = base64.b64decode(payload["ct"])
        ciphertext = ct_raw[:-16]
        tag = ct_raw[-16:]

        adata_json = json.dumps(adata, separators=(",", ":")).encode()

        cipher = AES.new(key, AES.MODE_GCM, nonce=iv)
        cipher.update(adata_json)
        compressed = cipher.decrypt_and_verify(ciphertext, tag)

        decompressed = zlib.decompress(compressed, -zlib.MAX_WBITS)
        paste_data = json.loads(decompressed)
        assert paste_data == {"paste": plaintext}


class TestUploadToPrivatebin:
    """Tests for the upload function with mocked HTTP."""

    @patch("app.utils.privatebin.http")
    @patch("app.utils.privatebin.AppInfo")
    def test_successful_upload_returns_url(
        self, mock_appinfo: MagicMock, mock_http: MagicMock
    ) -> None:
        mock_appinfo.return_value.app_version = "1.0.0"
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "status": 0,
            "id": "abc123",
            "url": f"{FAKE_SERVER}/?abc123",
            "deletetoken": "del456",
        }
        mock_http.post.return_value = mock_response

        success, url = upload_to_privatebin("test data", server=FAKE_SERVER)

        assert success is True
        assert url.startswith(f"{FAKE_SERVER}/?abc123#")
        assert len(url) > len(f"{FAKE_SERVER}/?abc123#")

        # Verify HTTP call
        call_kwargs = mock_http.post.call_args
        assert call_kwargs[0][0] == FAKE_SERVER  # positional url arg
        headers = call_kwargs[1]["headers"]
        assert headers["X-Requested-With"] == "JSONHttpRequest"
        assert headers["Content-Type"] == "application/json"
        assert "RimSort/" in headers["User-Agent"]
        assert call_kwargs[1]["timeout"] == 60
