import ctypes, time, os, subprocess, signal, shutil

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

APP_PATH = '/Users/pratikpradeshi/PracticeGo/apps/desktop/src-tauri/target/release/bundle/macos/PracticeGO.app'
APP_BIN = os.path.join(APP_PATH, 'Contents/MacOS/app')

disposable_root = '/tmp/practicego_disposable_gui_test'
if os.path.exists(disposable_root): shutil.rmtree(disposable_root)
disposable_data = os.path.join(disposable_root, 'Library/Application Support/PracticeGO')
disposable_db = os.path.join(disposable_data, 'practicego.sqlite')
os.makedirs(disposable_data, mode=0o700, exist_ok=True)

env = os.environ.copy()
env['HOME'] = disposable_root
env['PRACTICEGO_DATA_DIR'] = disposable_data
env['PRACTICEGO_DB_PATH'] = disposable_db
env['PRACTICEGO_MAX_MIGRATION'] = '7'

proc = subprocess.Popen([APP_BIN], env=env, preexec_fn=os.setsid)
try:
    time.sleep(6)
    subprocess.run(['osascript', '-e', f'tell application \"System Events\" to set frontmost of (first process whose unix id is {proc.pid}) to true'], capture_output=True)
    time.sleep(2)

    app_elem = as_lib.AXUIElementCreateApplication(proc.pid)
    err, children = get_ax(app_elem, 'AXChildren')
    print('app AXChildren count:', cf_lib.CFArrayGetCount(children) if children else 0)
    for i in range(cf_lib.CFArrayGetCount(children) if children else 0):
        c = cf_lib.CFArrayGetValueAtIndex(children, i)
        _, r = get_ax(c, 'AXRole')
        _, t = get_ax(c, 'AXTitle')
        print(f'Child {i}: role={cf_to_str(r)}, title={cf_to_str(t)}')
        if cf_to_str(r) == 'AXWindow':
            _, w_children = get_ax(c, 'AXChildren')
            print('  Window children count:', cf_lib.CFArrayGetCount(w_children) if w_children else 0)
            for j in range(cf_lib.CFArrayGetCount(w_children) if w_children else 0):
                item = cf_lib.CFArrayGetValueAtIndex(w_children, j)
                _, ir = get_ax(item, 'AXRole')
                err_sc, sc = get_ax(item, 'AXChildren')
                print(f'    [{j}] role={cf_to_str(ir)}: err={err_sc}, count={cf_lib.CFArrayGetCount(sc) if sc else 0}')
                if sc:
                    for k in range(cf_lib.CFArrayGetCount(sc)):
                        sub_item = cf_lib.CFArrayGetValueAtIndex(sc, k)
                        _, sir = get_ax(sub_item, 'AXRole')
                        _, sit = get_ax(sub_item, 'AXTitle')
                        err_ssc, ssc = get_ax(sub_item, 'AXChildren')
                        print(f'      [{k}] {cf_to_str(sir)} {cf_to_str(sit)}: subcount={cf_lib.CFArrayGetCount(ssc) if ssc else 0}')

finally:
    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    proc.wait(timeout=5)
    shutil.rmtree(disposable_root, ignore_errors=True)

