# Fluctara Deployment — Hetzner CX22

## Step 1: Order Server

1. Go to https://console.hetzner.cloud
2. Create project "Fluctara"
3. Add Server:
   - Location: **Helsinki** (closest to CH, GDPR-compliant)
   - Image: **Ubuntu 24.04**
   - Type: **CX22** (2 vCPU, 4 GB RAM, 40 GB SSD) — €4.35/month
   - SSH Key: add your public key
   - Name: `fluctara-prod`
4. Note the IP address

## Step 2: DNS

Add these records at your registrar:

```
api.fluctara.com    A    <server-ip>
```

## Step 3: Run Setup Script

```bash
ssh root@<server-ip>
curl -sSL https://raw.githubusercontent.com/anulum/fluctara/main/deploy/setup.sh | bash
```

Or manually copy `deploy/setup.sh` and run it.

## Step 4: Configure Secret

```bash
ssh root@<server-ip>
# Generate and set auth secret
echo "FLUCTARA_AUTH_SECRET=$(openssl rand -hex 32)" >> /opt/fluctara/.env
systemctl restart fluctara
```

## Step 5: TLS Certificate

```bash
ssh root@<server-ip>
certbot --nginx -d api.fluctara.com
```

## Step 6: Deploy Frontend

Locally:
```bash
cd fluctara.com
npm run build
# FTP upload build/ contents to shared hosting → fluctara.com
```

## Updating

```bash
ssh root@<server-ip>
cd /opt/fluctara
git pull
source .venv/bin/activate
pip install -e ".[all]"
alembic upgrade head
systemctl restart fluctara
```
