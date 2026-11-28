import ctypes, time, os, subprocess, signal, shutil

APP_PATH = '/Users/pratikpradeshi/PracticeGo/apps/desktop/src-tauri/target/release/bundle/macos/PracticeGO.app'

disposable_root = '/tmp/practicego_disposable_gui_test'
if os.path.exists(disposable_root): shutil.rmtree(disposable_root)
disposable_data = os.path.join(disposable_root, 'Library/Application Support/PracticeGO')
disposable_db = os.path.join(disposable_data, 'practicego.sqlite')
os.makedirs(disposable_data, mode=0o700, exist_ok=True)

open_cmd = [
    'open', '-n', APP_PATH,
    '--env', f'HOME={disposable_root}',
    '--env', f'PRACTICEGO_DATA_DIR={disposable_data}',
    '--env', f'PRACTICEGO_DB_PATH={disposable_db}',
    '--env', 'PRACTICEGO_MAX_MIGRATION=7'
]

print("Launching with open...")
subprocess.run(open_cmd, check=True)
time.sleep(5)

# Find PID of app
out = subprocess.check_output(['pgrep', '-x', 'app']).decode().strip().splitlines()
print("app PIDs found:", out)

as_lib = ctypes.cdll.LoadLibrary('/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices')
cf_lib = ctypes.cdll.LoadLibrary('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
as_lib.AXUIElementCreateApplication.restype = ctypes.c_void_p
as_lib.AXUIElementCreateApplication.argtypes = [ctypes.c_int]
as_lib.AXUIElementCopyAttributeValue.restype = ctypes.c_int
as_lib.AXUIElementCopyAttributeValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
cf_lib.CFStringCreateWithCString.restype = ctypes.c_void_p
cf_lib.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
cf_lib.CFArrayGetCount.restype = ctypes.c_long
cf_lib.CFArrayGetCount.argtypes = [ctypes.c_void_p]
cf_lib.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
cf_lib.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
cf_lib.CFStringGetCString.restype = ctypes.c_bool
cf_lib.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]

def make_cf_str(s):
    return cf_lib.CFStringCreateWithCString(None, s.encode('utf-8'), 0x08000100)

def cf_to_str(cf_val):
    if not cf_val: return ''
    buf = ctypes.create_string_buffer(512)
    if cf_lib.CFStringGetCString(cf_val, buf, 512, 0x08000100):
        return buf.value.decode('utf-8', errors='ignore')
    return ''

def get_ax(elem, attr_name):
    ref = ctypes.c_void_p()
    err = as_lib.AXUIElementCopyAttributeValue(elem, make_cf_str(attr_name), ctypes.byref(ref))
    return err, ref.value

for pid_str in out:
    pid = int(pid_str)
    app_elem = as_lib.AXUIElementCreateApplication(pid)
    err, children = get_ax(app_elem, 'AXChildren')
    print(f'PID {pid} AXChildren err={err}, count={cf_lib.CFArrayGetCount(children) if children else 0}')
    if children:
        for i in range(cf_lib.CFArrayGetCount(children)):
            c = cf_lib.CFArrayGetValueAtIndex(children, i)
            _, r = get_ax(c, 'AXRole')
            _, t = get_ax(c, 'AXTitle')
            print(f'  Child {i}: role={cf_to_str(r)}, title={cf_to_str(t)}')
            if cf_to_str(r) == 'AXWindow':
                err_w, w_ch = get_ax(c, 'AXChildren')
                print(f'  AXWindow children count: {cf_lib.CFArrayGetCount(w_ch) if w_ch else 0}')
                if w_ch:
                    for j in range(cf_lib.CFArrayGetCount(w_ch)):
                        item = cf_lib.CFArrayGetValueAtIndex(w_ch, j)
                        _, ir = get_ax(item, 'AXRole')
                        _, it = get_ax(item, 'AXTitle')
                        print(f'    [{j}] {cf_to_str(ir)} {cf_to_str(it)}')
                        err_sub, sub_ch = get_ax(item, 'AXChildren')
                        if err_sub == 0 and sub_ch:
                            print(f'      subcount: {cf_lib.CFArrayGetCount(sub_ch)}')
                            for k in range(cf_lib.CFArrayGetCount(sub_ch)):
                                sc = cf_lib.CFArrayGetValueAtIndex(sub_ch, k)
                                _, sr = get_ax(sc, 'AXRole')
                                _, st = get_ax(sc, 'AXTitle')
                                print(f'        [{k}] {cf_to_str(sr)} {cf_to_str(st)}')

# Clean up
subprocess.run(['killall', 'practicego-backend', 'app'])
time.sleep(1)
shutil.rmtree(disposable_root, ignore_errors=True)

