"""按 ComfyUI 主程序的加载方式（governance.pack_module_spec）模拟真实安装后的导入。"""

import importlib.util
import os
import sys

COMFY_ROOT = sys.argv[1] if len(sys.argv) > 1 else r"I:\ComfyUI\ComfyUI"
PKG_DIR = sys.argv[2] if len(sys.argv) > 2 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

sys.path.insert(0, COMFY_ROOT)

spec_factory = importlib.util.spec_from_file_location
try:
    from app import governance  # ComfyUI 自定义节点治理层

    spec_factory = governance.pack_module_spec
    print("使用 governance.pack_module_spec（与主程序一致）")
except Exception as exc:  # pragma: no cover
    print(f"governance 不可用，退回标准 spec_from_file_location：{exc}")

sys_module_name = PKG_DIR.replace(".", "_x_")
spec = spec_factory(sys_module_name, os.path.join(PKG_DIR, "__init__.py"))
module = importlib.util.module_from_spec(spec)
sys.modules[sys_module_name] = module
print(f"submodule_search_locations = {spec.submodule_search_locations}")
spec.loader.exec_module(module)

assert len(module.NODE_CLASS_MAPPINGS) == 10, module.NODE_CLASS_MAPPINGS
for key, cls in module.NODE_CLASS_MAPPINGS.items():
    schema = cls.INPUT_TYPES()
    print(f"  [ok] {key} → {cls.RETURN_TYPES}")
print("\n按主程序方式加载成功。")