import os
import staypresent

staypresent.cron(
    "https://monitor-h66e.onrender.com",  # 部署成功后 Render 分配的公开 URL
    interval=240  # 每 4 分钟 ping 一次，小于 15 分钟即可
)

staypresent.run(
    "main.py",
    port=int(os.getenv("PORT", 8080))
)
