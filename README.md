# CreditGuard — Ephemeral EKS FinOps POC

An end-to-end DevOps POC demonstrating **GitHub → GitHub Actions CI/CD → Docker (GHCR) → Kubernetes (EKS) → Terraform** with **minimum AWS credit burn** (`~$0.13–$0.15/hr` only while running).

## What CreditGuard Does
- **Idle Resource Hunter:** Scans AWS regions for unattached EBS volumes, unassociated Elastic IPs (`$0.005/hr`), active NAT Gateways (`$32.85/mo`), stopped EC2 instances, and old snapshots.
- **Credit & Spend Tracker:** Queries AWS Cost Explorer and estimates your remaining credit runway.
- **Redis Query Cache:** Caches Cost Explorer responses in Redis to prevent `$0.01/request` API fees.
- **EKS IRSA:** Authenticates to AWS securely from Kubernetes pods with **zero static AWS keys**.

---

## Cost-Saving Architecture
1. **No NAT Gateway (`$0/mo`):** EKS Spot nodes run in public subnets with an Internet Gateway.
2. **No AWS LoadBalancer (`$0/mo`):** Exposed via Kubernetes `ClusterIP` + `kubectl port-forward`.
3. **Spot Worker Nodes:** `t3.small` / `t3a.small` Spot (`desired_size = 1`).
4. **Standard-Support EKS (`1.35`):** Explicitly sets `upgrade_policy.support_type = "STANDARD"` (`$0.10/hr` instead of `$0.60/hr` Extended Support).
5. **Nightly Auto-Destroy:** `.github/workflows/eks-down.yml` automatically runs `terraform destroy` at `00:00 IST` (`18:30 UTC`) every night.

---

## Step 1: Push Local Code to GitHub

1. Create a new repository on GitHub (e.g., `creditguard-aws-poc`).
   > **Tip:** Making the repo **public** (or setting the GHCR package visibility to Public after first push) lets EKS pull images from `ghcr.io` with zero extra secrets or ECR costs.
2. From `d:\aws-poc`, initialize Git and push:
   ```powershell
   git init
   git branch -M main
   git add .
   git commit -m "Initial CreditGuard ephemeral EKS POC"
   git remote add origin https://github.com/<YOUR_GITHUB_USER>/<YOUR_REPO>.git
   git push -u origin main
   ```

---

## Step 2: One-Time AWS Bootstrap (Run Once Locally)

This creates the persistent S3 Terraform state bucket, GitHub OIDC IAM Role (no static AWS keys), and a `$10/mo` AWS Budget email alert.

```powershell
cd terraform\bootstrap
terraform init
terraform apply `
  -var="github_repo=<YOUR_GITHUB_USER>/<YOUR_REPO>" `
  -var="aws_region=ap-south-1" `
  -var="alert_email=<YOUR_EMAIL>"
```

Copy the two outputs (`tf_state_bucket` and `github_actions_role_arn`) into your GitHub repository:
- **Settings → Secrets and variables → Actions → Secrets**:
  - `AWS_ROLE_ARN` = `<github_actions_role_arn>`
- **Settings → Secrets and variables → Actions → Variables**:
  - `TF_STATE_BUCKET` = `<tf_state_bucket>`
  - `AWS_REGION` = `ap-south-1` *(optional, used by scheduled auto-destroy)*

---

## Step 3: Spin Up Ephemeral EKS & Deploy App

1. Go to **GitHub → Actions → Ephemeral EKS Up & Deploy → Run workflow**.
2. Wait ~12–15 minutes for Terraform + Docker + Kubernetes rollout to finish.
3. Access the live dashboard from your machine:
   ```powershell
   aws eks update-kubeconfig --region ap-south-1 --name creditguard-ephemeral
   kubectl -n creditguard port-forward svc/creditguard 8080:80
   ```
4. Open `http://localhost:8080`.

---

## Step 4: Tear Down Immediately After Demo

Run **GitHub → Actions → Ephemeral EKS Down (Auto-Destroy) → Run workflow** whenever you finish (or let the nightly `00:00 IST` cron destroy it automatically).
