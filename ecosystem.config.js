module.exports = {
    apps: [
      {
        name: "reset-model-status",
        script: "model_dev/reset_model_status.py",  // ✔️ 폴더 포함 경로로 수정
        interpreter: "/home/ec2-user/miniconda3/envs/myenv/bin/python",
        cron_restart: "0 17 * * *", // ✔️ 매일 오후 5시
        autorestart: false,
        watch: false
      }
    ]
  }
  