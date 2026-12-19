import os
import sys
from PIL import Image
import PIL.ImageOps


for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(errors='replace')
    except Exception:
        pass

SPRITE_TABLE = 0x60000
SPRITE_TABLE_END = 0x70000
INFO_TABLE = 0x100000
INFO_COUNT = (0x1003F4 - 0x100000) // 4
BASE = 0x100000
CHECKSUM_AT = 0x3FFFFE


PASSWORD = 'Ruimusume'

AUTH_DIR = os.path.join(os.path.expanduser('~'), 'SpriteInject')
AUTH_FILE = os.path.join(AUTH_DIR, 'auth.key')

_OLD_DIRS = [
    os.path.join(os.path.expanduser('~'), 'SpriteInjectV10'),
    os.path.join(os.environ.get('APPDATA') or '', 'SpriteInjectV10'),
]
OLD_AUTH_FILES = [os.path.join(d, 'auth.key') for d in _OLD_DIRS]


def _cached_token(path):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return f.read().strip()
    except Exception:
        return None


def _save_token(token):
    try:
        os.makedirs(AUTH_DIR, exist_ok=True)
        with open(AUTH_FILE, 'w', encoding='utf-8') as f:
            f.write(token)
        return True
    except Exception as e:
        print('密码正确，但保存记录失败：%s' % e)
        return False


def _auth_token():
    import hashlib
    return hashlib.sha256(('SpriteInjectV10|' + PASSWORD).encode('utf-8')).hexdigest()


def _read_password():
    prompt = '请输入密码：'
    interactive = False
    try:
        interactive = bool(sys.stdin and sys.stdin.isatty())
    except Exception:
        pass

    if interactive and os.name == 'nt':
        try:
            import msvcrt
            sys.stdout.write(prompt)
            sys.stdout.flush()
            chars = []
            while True:
                ch = msvcrt.getwch()
                if ch in ('\r', '\n'):
                    break
                if ch in ('\x08', '\x7f'):
                    if chars:
                        chars.pop()
                        sys.stdout.write('\b \b')
                        sys.stdout.flush()
                    continue
                if ch in ('\x00', '\xe0'):
                    msvcrt.getwch()
                    continue
                chars.append(ch)
                sys.stdout.write(ch)
                sys.stdout.flush()
            sys.stdout.write('\n')
            sys.stdout.flush()
            return ''.join(chars)
        except KeyboardInterrupt:
            sys.stdout.write('\n')
            sys.stdout.flush()
            return None
        except Exception:
            pass

    try:
        sys.stdout.write(prompt)
        sys.stdout.flush()
        return sys.stdin.readline()
    except Exception:
        return None


def check_password():
    token = _auth_token()
    if _cached_token(AUTH_FILE) == token:
        return True


    for old in OLD_AUTH_FILES:
        if old != AUTH_FILE and _cached_token(old) == token:
            if _save_token(token):
                try:
                    os.remove(old)
                    os.rmdir(os.path.dirname(old))
                except Exception:
                    pass
            return True

    pw = _read_password()
    if pw is None:
        return False
    if pw.strip() != PASSWORD:
        print('密码错误，已退出。')
        return False

    if _save_token(token):
        print('密码正确，已记住，以后不再询问。')
    return True


def getINT16(F, a):
    return F[a] | F[a + 1] << 8


def getINT32(F, a):
    return F[a] | F[a + 1] << 8 | F[a + 2] << 16 | F[a + 3] << 24


def dec16(F, a):
    return ~getINT16(F, a) + 0x10000


def dec32(F, a):
    return ~getINT32(F, a) + 0x100000000


def Color2RGB(PIX_16):
    MASK5, MASK6 = 31, 63
    b = ~((PIX_16 & MASK5) << 3) & 255
    g = ~((PIX_16 >> 5 & MASK6) << 2) & 255
    r = ~((PIX_16 >> 11 & MASK5) << 3) & 255
    if PIX_16 == 0xF81F:
        return (r, g, b, 0)
    return (r, g, b, 255)


def Color216bit(RBG):
    R = RBG[0] >> 3
    G = RBG[1] >> 2
    B = RBG[2] >> 3
    return R << 11 | G << 5 | B


class DimFile:
    def __init__(self, path):
        self.path = path
        self.name = os.path.splitext(os.path.basename(path))[0]
        with open(path, 'rb') as f:
            self.F = f.read()

        info = [dec32(self.F, a) for a in range(INFO_TABLE, INFO_TABLE + INFO_COUNT * 4, 4)]
        self.info = info
        self.count = info[18]


        max_fit = (SPRITE_TABLE_END - SPRITE_TABLE) // 4
        if self.count <= 0 or self.count > max_fit:
            print('! 精灵数量字段异常(%r)，已限制到 %d' % (self.count, max_fit))
            self.count = min(max(self.count, 0), max_fit)
        self.size = [dec16(self.F, a) for a in
                     range(SPRITE_TABLE, SPRITE_TABLE + 4 * self.count, 2)]


        self.data_start = info[19] + BASE
        self.offsets = []
        pos = self.data_start
        for i in range(self.count):
            w, h = self.size[2 * i], self.size[2 * i + 1]
            need = 2 * max(w, 0) * max(h, 0)
            self.offsets.append((pos, w, h, need))
            pos += need

        print('%s: %d 个精灵, 数据起点 0x%X, 文件大小 0x%X'
              % (self.name, self.count, self.data_start, len(self.F)))


    def export_sprites(self):
        out = self.name
        if not os.path.isdir(out):
            os.makedirs(out)
        F = self.F
        done = skipped = 0
        for i in range(self.count):
            pos, w, h, need = self.offsets[i]
            if w <= 0 or h <= 0:
                skipped += 1
                print('  - #%d 尺寸无效(%dx%d)，跳过' % (i, w, h))
                continue
            if pos + need > len(F):
                print('  ! #%d 数据越界(需要 0x%X 字节)，提前结束导出' % (i, need))
                break
            buf = bytearray(w * h * 4)
            p = 0
            for x in range(pos, pos + need, 2):
                r, g, b, a = Color2RGB(F[x + 1] << 8 | F[x])
                o = p * 4
                buf[o] = r
                buf[o + 1] = g
                buf[o + 2] = b
                buf[o + 3] = a
                p += 1
            im = Image.frombytes('RGBA', (w, h), bytes(buf))
            im.save(os.path.join(out, '%s_%d_.PNG' % (self.name, i)), 'PNG')
            im.save(os.path.join(out, '%s_%d_.BMP' % (self.name, i)))
            done += 1
        print('  导出完成：%d 张精灵图，跳过 %d 张' % (done, skipped))
        self.export_all(out)

    def export_all(self, out):
        F = self.F
        X = 80
        total = len(F) // 2
        Y = total // X + (1 if total % X else 0)
        buf = bytearray(X * Y * 4)
        for i in range(total):
            x = i * 2
            r, g, b, a = Color2RGB(F[x + 1] << 8 | F[x])
            o = i * 4
            buf[o] = r
            buf[o + 1] = g
            buf[o + 2] = b
            buf[o + 3] = a
        im = Image.frombytes('RGBA', (X, Y), bytes(buf))
        im.save(os.path.join(out, '%s_ALL.PNG' % self.name), 'PNG')
        im.save(os.path.join(out, '%s_ALL.BMP' % self.name))
        print('  总图已生成：%s_ALL.PNG' % self.name)


    def inject(self):
        out = self.name
        data = bytearray(self.F)
        found = 0
        for i in range(self.count):
            pos, w, h, need = self.offsets[i]
            if w <= 0 or h <= 0:
                continue
            fn = os.path.join(out, '%s_%d_MOD.BMP' % (self.name, i))
            if not os.path.isfile(fn):
                continue
            print('  注入 %s' % os.path.basename(fn))
            img = Image.open(fn).convert('RGB')
            img = PIL.ImageOps.invert(img)
            if img.size != (w, h):
                print('  ! 尺寸不符(期望 %dx%d)，已跳过' % (w, h))
                continue
            if pos + need > len(data):
                print('  ! 地址越界，已跳过')
                continue
            px = img.load()
            k = pos
            for Y in range(h):
                for X in range(w):
                    v = Color216bit(px[X, Y])
                    data[k] = v & 255
                    data[k + 1] = v >> 8 & 255
                    k += 2
            found += 1

        if not found:
            return 0, None

        checksum = 0
        for a in range(0, len(data) - 2, 2):
            checksum = checksum + ~(data[a] | data[a + 1] << 8)
        checksum = checksum & 65535 ^ 65535
        at = CHECKSUM_AT if len(data) > CHECKSUM_AT + 1 else len(data) - 2
        data[at] = checksum & 255
        data[at + 1] = checksum >> 8 & 255
        out_fn = self.name + '_MOD.DIM'
        with open(out_fn, 'wb') as f:
            f.write(bytes(data))
        return found, (out_fn, checksum)


def print_howto(name):
    print('')
    print('=' * 66)
    print(' 怎么做 MOD（替换精灵图）')
    print('=' * 66)
    print('  1. 打开  %s\\%s_0_.BMP   （画图 / PS / Aseprite 都行）' % (name, name))
    print('  2. 改图，但【不要改尺寸】，宽高必须和原图一模一样')
    print('  3. 另存为 BMP，文件名在编号后面加 _MOD：')
    print('         %s\\%s_0_MOD.BMP' % (name, name))
    print('  4. 把同一个 DIM 文件再拖到本程序上运行一次')
    print('     会生成  %s_MOD.DIM   这就是改好的文件' % name)
    print('')
    print('  说明：只改你想改的那几张就行，没做 _MOD 的精灵保持原样；')
    print('        原图透明的部分不要填色、也不要擦成透明；')
    print('        文件名必须是 <DIM文件名>_<编号>_MOD.BMP。')
    print('')
    print('  Sprite Inject v11    制作：Ruimusume')


def print_done(name, found, out_fn, checksum):
    print('')
    print('=' * 66)
    print(' 完成：%s （注入 %d 张，CheckSUM 0x%04X）' % (out_fn, found, checksum))
    print('=' * 66)
    print('  把它改名成需要的名字（如 %s.bin）放回设备即可。' % name)
    print('  源文件没有被修改，改坏了重跑一遍就好。')
    print('  想继续改别的精灵：改好存成 *_MOD.BMP，再运行一次本程序。')


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else 'DIM.DIM'
    if not os.path.isfile(path):
        print('找不到文件：%s' % path)
        print('用法：把 DIM 文件拖到本程序（exe / .pyw）或 bat 上，')
        print('      或命令行：Sprite Inject v10 fixed.exe 你的文件.bin')
        pause()
        return

    path = os.path.abspath(path)
    os.chdir(os.path.dirname(path))
    if not check_password():
        pause()
        return
    dim = DimFile(path)
    dim.export_sprites()
    found, res = dim.inject()
    if found:
        print_done(dim.name, found, res[0], res[1])
    else:
        print_howto(dim.name)
    pause()


def pause():
    if os.environ.get('SPRITE_INJECT_NO_PAUSE'):
        return
    try:
        if sys.stdin and sys.stdin.isatty():
            input('\n按回车退出...')
    except Exception:
        pass


if __name__ == '__main__':
    main()
