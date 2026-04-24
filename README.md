# Mercari Telegram Monitor

This monitors the Mercari search below and sends Telegram alerts when new matching items appear.

Default search:

`https://jp.mercari.com/search?keyword=tourpro2&item_condition_id=1%2C2&price_min=10009&status=on_sale&price_max=14000`

## Local run

```powershell
pip install -r requirements.txt
python -m playwright install chromium
python mercari_monitor.py
```

## Telegram setup

Set these environment variables or GitHub repository secrets:

- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`

## GitHub Actions

The workflow runs every 10 minutes, stores the last seen items in `state/mercari_tourpro2.json`, and pushes the updated state back to the repo.

