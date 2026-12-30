module.exports = {
  apps: [
    {
      name: "efterklok-web",
      cwd: __dirname,
      script: "./venv/bin/uvicorn",
      args: "app.main:app --host 127.0.0.1 --port 8002",
      interpreter: "none",
      autorestart: true,
      max_restarts: 10,
      restart_delay: 3000,
    },
    {
      name: "efterklok-nightly",
      cwd: __dirname,
      script: "./venv/bin/python",
      args: "-m app.jobs.nightly_eval",
      interpreter: "none",
      autorestart: false,
      cron_restart: "30 3 * * *",
    },
  ],
};
