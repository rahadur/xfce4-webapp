import io
import tarfile


def tarball(files, top="vimium-2.4.2", extra=()):
    """A gzip'd tarball shaped like a GitHub source archive: {relative path: bytes}."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        d = tarfile.TarInfo(top)
        d.type = tarfile.DIRTYPE
        tar.addfile(d)
        for name, data in files.items():
            info = tarfile.TarInfo(f"{top}/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        for info in extra:
            tar.addfile(info)
    return buf.getvalue()


VIMIUM_TARBALL = tarball({
    "manifest.json": b'{"manifest_version": 3, "name": "Vimium", "version": "2.4.2"}',
    "content_scripts/vimium.js": b"// fake",
    "lib/settings.js": b'const defaultOptions = {\n  keyMappings: "# Insert your preferred key mappings here.",\n};\n',
})
