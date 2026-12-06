"""QR-коды для ценников."""

from base64 import b64encode
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import qrcode


def qr_png(url):
    image = qrcode.make(url, box_size=8, border=4)
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def data_uri(image, mime="image/png"):
    return f"data:{mime};base64," + b64encode(image).decode("ascii")


def qr_archive(files):
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for name, image in files:
            archive.writestr(f"{name}.png", image)
    return output.getvalue()
