"""Keep only resized pixels from host-provided Discord attachments."""
import asyncio
import re
from io import BytesIO
from uuid import uuid4

import discord
from PIL import Image, ImageOps

LIMIT = 8 * 1024 * 1024
SLOTS = {'whole': 'Off the smoker', 'sliced': 'The slice'}


def encode(raw):
    try:
        with Image.open(BytesIO(raw), formats=('JPEG','PNG','WEBP')) as im:
            if im.width * im.height > 25_000_000 or getattr(im, 'is_animated', False):
                raise ValueError
            im.thumbnail((1600,1600))
            pixels = ImageOps.exif_transpose(im).convert('RGB')
            pixels.info.clear()
            out = BytesIO()
            pixels.save(out, format='JPEG', quality=85, optimize=True)
            return out.getvalue()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise ValueError('Use a still JPEG, PNG or WebP up to 25 megapixels.') from None


async def prepare(whole, sliced):
    result = {}
    for slot, attachment in (('whole',whole), ('sliced',sliced)):
        if attachment is None:
            continue
        if attachment.size > LIMIT:
            raise ValueError('Each photo must be 8 MiB or smaller.')
        raw = await attachment.read()
        if len(raw) > LIMIT:
            raise ValueError('Each photo must be 8 MiB or smaller.')
        result[slot] = await asyncio.to_thread(encode, raw)
    return result


def store(folder, s, images):
    if images:
        folder.mkdir(parents=True, exist_ok=True)
    for slot, content in images.items():
        filename = uuid4().hex + '.jpg'
        (folder / filename).write_bytes(content)
        s.setdefault('photos', {})[slot] = filename


def gallery(folder, s):
    result = []
    for slot, caption in SLOTS.items():
        name = s.get('photos', {}).get(slot, '')
        if not re.fullmatch('[0-9a-f]{32}[.]jpg', name):
            continue
        try:
            raw = (folder / name).read_bytes()
        except OSError:
            continue
        result.append((discord.Embed(title=caption, color=0x51DCBB).set_image(
            url=f'attachment://{slot}.jpg'), discord.File(BytesIO(raw), filename=slot+'.jpg',
                                                          description=caption)))
    return result
