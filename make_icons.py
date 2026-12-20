import zlib, struct
def png(size, path):
    rows=[]; c=size//2; t=size//8
    for y in range(size):
        row=bytearray([0])
        for x in range(size):
            plus = (abs(x-c)<t and abs(y-c)<size*0.28) or (abs(y-c)<t and abs(x-c)<size*0.28)
            row += bytes((255,255,255) if plus else (185,28,28))
        rows.append(bytes(row))
    raw=b''.join(rows)
    def ch(t,d): return struct.pack('>I',len(d))+t+d+struct.pack('>I',zlib.crc32(t+d)&0xffffffff)
    open(path,'wb').write(b'\x89PNG\r\n\x1a\n'+ch(b'IHDR',struct.pack('>IIBBBBB',size,size,8,2,0,0,0))+ch(b'IDAT',zlib.compress(raw))+ch(b'IEND',b''))
png(192,'static/icons/icon-192.png'); png(512,'static/icons/icon-512.png')
