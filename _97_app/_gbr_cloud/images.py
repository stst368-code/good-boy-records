"""Read bounded image geometry without a native image decoder in the API Worker."""
def dimensions(raw):
    width=height=0
    if raw.startswith(b'\x89PNG\r\n\x1a\n') and len(raw)>=24:
        width=int.from_bytes(raw[16:20],'big');height=int.from_bytes(raw[20:24],'big')
    elif raw.startswith(b'\xff\xd8'):
        at=2
        while at+4<len(raw):
            if raw[at]!=255:raise ValueError('Invalid JPEG header')
            marker=raw[at+1];at+=2
            if marker in {0xd8,0xd9}:continue
            length=int.from_bytes(raw[at:at+2],'big')
            if length<2:raise ValueError('Invalid JPEG marker')
            if marker in {0xc0,0xc1,0xc2,0xc3,0xc5,0xc6,0xc7,0xc9,0xca,0xcb,0xcd,0xce,0xcf}:
                height=int.from_bytes(raw[at+3:at+5],'big');width=int.from_bytes(raw[at+5:at+7],'big');break
            at+=length
    elif raw[:4]==b'RIFF' and raw[8:12]==b'WEBP':
        kind=raw[12:16]
        if kind==b'VP8X' and len(raw)>=30:width=1+int.from_bytes(raw[24:27],'little');height=1+int.from_bytes(raw[27:30],'little')
        elif kind==b'VP8L' and len(raw)>=25 and raw[20]==0x2f:
            value=int.from_bytes(raw[21:25],'little');width=1+(value&0x3fff);height=1+((value>>14)&0x3fff)
        elif kind==b'VP8 ' and raw[23:26]==b'\x9d\x01\x2a' and len(raw)>=30:width=int.from_bytes(raw[26:28],'little')&0x3fff;height=int.from_bytes(raw[28:30],'little')&0x3fff
    if not 1<=width<=16000 or not 1<=height<=16000 or width*height>32_000_000:raise ValueError('Use an image up to 32 megapixels')
    return width,height
