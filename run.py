import os
import staypresent

staypresent.run(
    "main.py",                    # 你的原始脚本文件名
    port=int(os.getenv("PORT", 8080))  # 动态读取 Render 分配的端口
)
