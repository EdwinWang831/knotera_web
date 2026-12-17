"""Office documents and images, as the PDF everything else reads.

A lecture often arrives as PowerPoint or Word, a blackboard as a phone photo. They become PDF when they are
registered — LibreOffice for documents, Pillow for images (turned upright by their EXIF orientation) — and from then
on they are PDFs like any other: pages to read and mark, text to recognise. A document's id stays the hash of the file
that was uploaded, so the same file uploaded again is the same document.
"""
import io
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from fastapi import HTTPException

OFFICE = {'.doc', '.docx', '.ppt', '.pptx', '.pps', '.ppsx', '.xls', '.xlsx', '.odt', '.odp', '.ods', '.rtf'}
IMAGES = {'.jpg', '.jpeg', '.png', '.webp', '.bmp', '.gif', '.tif', '.tiff'}
ACCEPTED = 'PDF、PPT、Word、Excel 或图片'
TIMEOUT = 180
SLOTS = threading.Semaphore(2)     # LibreOffice is heavy: two conversions at a time
A4_LONG_INCHES = 11.69


def is_pdf(path):
    with open(path, 'rb') as f:
        return f.read(1024).lstrip().startswith(b'%PDF')


def kind_of(path, name):
    """'pdf', 'office', 'image', or None for anything else. A file named .pdf stays a PDF (and is refused as one if it
    is not readable)."""
    ext = Path(name).suffix.lower()
    if ext == '.pdf' or is_pdf(path):
        return 'pdf'
    with open(path, 'rb') as f:
        head = f.read(12)
    if ext in IMAGES or head[:3] == b'\xff\xd8\xff' or head[:8] == b'\x89PNG\r\n\x1a\n' or (head[:4] == b'RIFF' and head[8:12] == b'WEBP'):
        return 'image'
    if ext in OFFICE:
        return 'office'
    return None


def office_pdf(path, ext):
    binary = shutil.which('soffice') or shutil.which('libreoffice')
    if not binary:
        raise HTTPException(503, '服务器还没有安装 LibreOffice，暂时只能放 PDF 和图片。')
    with SLOTS, tempfile.TemporaryDirectory(prefix='knotera-convert-') as work:
        work = Path(work)
        source = work / ('source' + ext)
        shutil.copyfile(path, source)
        # a profile of its own, so conversions never share LibreOffice's lock or settings
        command = [binary, f'-env:UserInstallation={(work / "profile").as_uri()}', '--headless', '--norestore', '--nolockcheck',
                   '--nodefault', '--nologo', '--convert-to', 'pdf', '--outdir', str(work / 'out'), str(source)]
        try:
            run = subprocess.run(command, capture_output=True, timeout=TIMEOUT, env={**os.environ, 'HOME': str(work)})
        except subprocess.TimeoutExpired:
            raise HTTPException(422, '转换超时，没能把这个文件转成 PDF。可以先在电脑上另存为 PDF 再放进来。') from None
        out = work / 'out' / 'source.pdf'
        if run.returncode != 0 or not out.is_file() or not out.stat().st_size:
            raise HTTPException(422, '没能把这个文件转成 PDF（可能已损坏或设了密码）。可以先在电脑上另存为 PDF 再放进来。')
        return out.read_bytes()


def image_pdf(path):
    """One page, upright, its long side as long as an A4 page's."""
    from PIL import Image, ImageOps
    try:
        with Image.open(path) as image:
            image = ImageOps.exif_transpose(image).convert('RGB')
            out = io.BytesIO()
            image.save(out, 'PDF', resolution=max(image.size) / A4_LONG_INCHES, quality=92)
            return out.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError):
        raise HTTPException(422, '这张图片打不开或太大。') from None


def as_pdf(path, name):
    """The PDF bytes for an uploaded file that is not a PDF, and the name it is registered under; None for a PDF."""
    kind = kind_of(path, name)
    if kind == 'pdf':
        return None
    if kind is None:
        raise HTTPException(415, f'只能放 {ACCEPTED}。')
    data = image_pdf(path) if kind == 'image' else office_pdf(path, Path(name).suffix.lower())
    return data, (Path(name).stem or '资料') + '.pdf'
