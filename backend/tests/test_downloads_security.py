"""Security tests for CDN URLs, redirects, filenames, hashes, and atomic download staging."""

from __future__ import annotations

import hashlib
from pathlib import Path

import httpx
import pytest

from app.security.downloads import (
    MODRINTH_CDN_HOSTS,
    DownloadFormatError,
    DownloadHashMismatchError,
    DownloadSecurityError,
    DownloadSizeLimitError,
    sanitize_download_filename,
    validate_cdn_download_url,
    validate_expected_hashes,
    verify_datapack_zip_structure,
)
from app.services.content_downloader import (
    cleanup_staged_downloads,
    commit_staged_downloads,
    download_verified_file,
)


def _fake_jar_bytes(payload: bytes = b"mod-content") -> bytes:
    return b"PK\x03\x04" + payload


def test_validate_cdn_download_url_rejects_unsafe_urls() -> None:
    ok = validate_cdn_download_url(
        "https://cdn.modrinth.com/data/abc/versions/123/mod.jar",
        allowed_hosts=MODRINTH_CDN_HOSTS,
    )
    assert ok == "https://cdn.modrinth.com/data/abc/versions/123/mod.jar"

    bad_urls = [
        "",
        "http://cdn.modrinth.com/data/abc/mod.jar",
        "https://evil.example.com/mod.jar",
        "https://user:pass@cdn.modrinth.com/mod.jar",
        "https://cdn.modrinth.com:8443/mod.jar",
        "https://cdn.modrinth.com/mod.jar#frag",
        "https://cdn.modrinth.com/",
        "https://cdn.modrinth.com/mod.jar\nEvil: 1",
    ]
    for raw in bad_urls:
        with pytest.raises(DownloadSecurityError):
            validate_cdn_download_url(raw, allowed_hosts=MODRINTH_CDN_HOSTS)


def test_sanitize_download_filename_blocks_traversal_and_hidden() -> None:
    assert (
        sanitize_download_filename("fabric-api-0.105.0+1.21.1.jar")
        == "fabric-api-0.105.0+1.21.1.jar"
    )
    assert sanitize_download_filename("My Mod (1.21).jar") == "My Mod (1.21).jar"

    bad_names = [
        "",
        " ../evil.jar",
        "../evil.jar",
        "sub/evil.jar",
        "sub\\evil.jar",
        ".hidden.jar",
        "evil.zip",
        "evil.jar\x00.txt",
        "a..b.jar",
        "mod:1.jar",
    ]
    for name in bad_names:
        with pytest.raises(DownloadSecurityError):
            sanitize_download_filename(name)


def test_validate_expected_hashes_requires_valid_digest() -> None:
    with pytest.raises(DownloadSecurityError):
        validate_expected_hashes({})
    with pytest.raises(DownloadSecurityError):
        validate_expected_hashes({"sha512": "not-hex"})
    valid = validate_expected_hashes({"SHA512": "a" * 128})
    assert valid == {"sha512": "a" * 128}


@pytest.mark.asyncio
async def test_download_verified_file_success_and_redirect_on_allowed_cdn(tmp_path: Path) -> None:
    jar_data = _fake_jar_bytes(b"hello-fabric")
    sha512 = hashlib.sha512(jar_data).hexdigest()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/step1"):
            return httpx.Response(
                302,
                headers={"Location": "https://cdn.modrinth.com/data/step2/fabric.jar"},
            )
        return httpx.Response(
            200,
            content=jar_data,
            headers={"Content-Length": str(len(jar_data))},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        staged = await download_verified_file(
            client=client,
            url="https://cdn.modrinth.com/data/step1",
            allowed_hosts=MODRINTH_CDN_HOSTS,
            target_dir=tmp_path,
            filename="fabric.jar",
            expected_hashes={"sha512": sha512},
            max_bytes=1024 * 1024,
            min_free_reserve_bytes=0,
        )
        assert staged.temp_path.is_file()
        assert staged.temp_path.name.startswith(".voxelpod-mod.tmp.")
        assert not staged.target_path.exists()
        commit_staged_downloads([staged])
        assert staged.target_path.read_bytes() == jar_data
        assert not staged.temp_path.exists()


@pytest.mark.asyncio
async def test_download_verified_file_blocks_foreign_redirect_and_too_many_hops(
    tmp_path: Path,
) -> None:
    def foreign_redirect(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://attacker.example/evil.jar"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(foreign_redirect)) as client:
        with pytest.raises(DownloadSecurityError, match="not allowlisted"):
            await download_verified_file(
                client=client,
                url="https://cdn.modrinth.com/data/mod.jar",
                allowed_hosts=MODRINTH_CDN_HOSTS,
                target_dir=tmp_path,
                filename="mod.jar",
                expected_hashes={"sha512": "0" * 128},
                max_bytes=1024 * 1024,
                min_free_reserve_bytes=0,
            )

    def infinite_redirect(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://cdn.modrinth.com/loop"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(infinite_redirect)) as client:
        with pytest.raises(DownloadSecurityError, match="Too many redirects"):
            await download_verified_file(
                client=client,
                url="https://cdn.modrinth.com/loop",
                allowed_hosts=MODRINTH_CDN_HOSTS,
                target_dir=tmp_path,
                filename="mod.jar",
                expected_hashes={"sha512": "0" * 128},
                max_bytes=1024 * 1024,
                min_free_reserve_bytes=0,
            )


@pytest.mark.asyncio
async def test_download_verified_file_rejects_size_hash_and_bad_magic(tmp_path: Path) -> None:
    # 1. Size limit exceeded via stream without Content-Length header
    big_jar = _fake_jar_bytes(b"x" * 2048)
    big_sha = hashlib.sha512(big_jar).hexdigest()

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, content=big_jar))
    ) as client:
        with pytest.raises(DownloadSizeLimitError):
            await download_verified_file(
                client=client,
                url="https://cdn.modrinth.com/big.jar",
                allowed_hosts=MODRINTH_CDN_HOSTS,
                target_dir=tmp_path,
                filename="big.jar",
                expected_hashes={"sha512": big_sha},
                max_bytes=512,
                min_free_reserve_bytes=0,
            )
    assert list(tmp_path.iterdir()) == []  # noqa: ASYNC240

    # 2. Hash mismatch cleans up temp file
    small_jar = _fake_jar_bytes(b"abc")
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, content=small_jar))
    ) as client:
        with pytest.raises(DownloadHashMismatchError):
            await download_verified_file(
                client=client,
                url="https://cdn.modrinth.com/mod.jar",
                allowed_hosts=MODRINTH_CDN_HOSTS,
                target_dir=tmp_path,
                filename="mod.jar",
                expected_hashes={"sha512": "f" * 128},
                max_bytes=1024 * 1024,
                min_free_reserve_bytes=0,
            )
    assert list(tmp_path.iterdir()) == []  # noqa: ASYNC240

    # 3. Non-JAR magic bytes (e.g. HTML error page) rejected
    html_bytes = b"<html>not a jar</html>"
    html_sha = hashlib.sha512(html_bytes).hexdigest()
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, content=html_bytes))
    ) as client:
        with pytest.raises(DownloadFormatError):
            await download_verified_file(
                client=client,
                url="https://cdn.modrinth.com/bad.jar",
                allowed_hosts=MODRINTH_CDN_HOSTS,
                target_dir=tmp_path,
                filename="bad.jar",
                expected_hashes={"sha512": html_sha},
                max_bytes=1024 * 1024,
                min_free_reserve_bytes=0,
            )
    assert list(tmp_path.iterdir()) == []  # noqa: ASYNC240


@pytest.mark.asyncio
async def test_download_verified_file_rejects_symlink_target_dir(tmp_path: Path) -> None:
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    link_dir = tmp_path / "mods"
    link_dir.symlink_to(real_dir)

    jar_data = _fake_jar_bytes(b"ok")
    sha = hashlib.sha512(jar_data).hexdigest()

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, content=jar_data))
    ) as client:
        with pytest.raises(DownloadSecurityError, match="symlink"):
            await download_verified_file(
                client=client,
                url="https://cdn.modrinth.com/ok.jar",
                allowed_hosts=MODRINTH_CDN_HOSTS,
                target_dir=link_dir,
                filename="ok.jar",
                expected_hashes={"sha512": sha},
                max_bytes=1024 * 1024,
                min_free_reserve_bytes=0,
            )

    # Verify cleanup_staged_downloads helper removes temp files
    temp_file = real_dir / ".voxelpod-mod.tmp.test"
    temp_file.write_bytes(b"tmp")
    from app.services.content_downloader import StagedDownload

    cleanup_staged_downloads(
        [
            StagedDownload(
                temp_path=temp_file,
                target_path=real_dir / "ok.jar",
                filename="ok.jar",
                size_bytes=3,
                sha256="0" * 64,
                sha512="0" * 128,
                sha1="0" * 40,
            )
        ]
    )
    assert not temp_file.exists()


def test_verify_datapack_zip_structure(tmp_path: Path) -> None:
    import zipfile

    valid_zip = tmp_path / "valid.zip"
    with zipfile.ZipFile(valid_zip, "w") as zf:
        zf.writestr("pack.mcmeta", '{"pack":{"pack_format":61,"description":"Test"}}')
    verify_datapack_zip_structure(valid_zip)

    missing_meta = tmp_path / "missing.zip"
    with zipfile.ZipFile(missing_meta, "w") as zf:
        zf.writestr("data/test/loot_table/a.json", "{}")
    with pytest.raises(DownloadFormatError, match="missing a root pack.mcmeta"):
        verify_datapack_zip_structure(missing_meta)

    nested_only = tmp_path / "nested.zip"
    with zipfile.ZipFile(nested_only, "w") as zf:
        zf.writestr("sub/pack.mcmeta", '{"pack":{"pack_format":61}}')
    with pytest.raises(DownloadFormatError, match="missing a root pack.mcmeta"):
        verify_datapack_zip_structure(nested_only)

    bad_json = tmp_path / "bad_json.zip"
    with zipfile.ZipFile(bad_json, "w") as zf:
        zf.writestr("pack.mcmeta", "{not-json")
    with pytest.raises(DownloadFormatError, match="valid UTF-8 JSON"):
        verify_datapack_zip_structure(bad_json)

    missing_pack_key = tmp_path / "no_pack_key.zip"
    with zipfile.ZipFile(missing_pack_key, "w") as zf:
        zf.writestr("pack.mcmeta", '{"other":1}')
    with pytest.raises(DownloadFormatError, match="must contain a 'pack' object"):
        verify_datapack_zip_structure(missing_pack_key)

    oversized_meta = tmp_path / "oversized.zip"
    with zipfile.ZipFile(oversized_meta, "w") as zf:
        zf.writestr("pack.mcmeta", "x" * (260 * 1024))
    with pytest.raises(DownloadFormatError, match="exceeds maximum allowed size"):
        verify_datapack_zip_structure(oversized_meta)

    corrupt_zip = tmp_path / "corrupt.zip"
    corrupt_zip.write_bytes(b"PK\x03\x04not-a-real-zip")
    with pytest.raises(DownloadFormatError, match="not a valid ZIP archive"):
        verify_datapack_zip_structure(corrupt_zip)
