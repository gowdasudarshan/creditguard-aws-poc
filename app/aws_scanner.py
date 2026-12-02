"""AWS Cost Explorer and multi-region idle resource scanner for CreditGuard."""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import boto3
from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError

HOURS_PER_MONTH = 730
EIP_HOURLY_USD = 0.005
NAT_GW_HOURLY_USD = 0.045
EBS_GB_MONTHLY_USD = {"gp3": 0.08, "gp2": 0.10, "io1": 0.125, "io2": 0.125, "st1": 0.045, "sc1": 0.015}
SNAPSHOT_GB_MONTHLY_USD = 0.05


@dataclass
class IdleResource:
    """Represents a single idle or potentially wasteful AWS resource."""

    region: str
    resource_type: str
    resource_id: str
    name: str
    reason: str
    estimated_monthly_usd: float


def get_scan_regions() -> list[str]:
    """Return configured AWS regions to scan for idle resources."""
    raw = os.getenv("SCAN_REGIONS", "ap-south-1,us-east-1")
    return [r.strip() for r in raw.split(",") if r.strip()]


def get_credit_balance() -> float:
    """Return configured starting AWS credit balance in USD."""
    try:
        return max(0.0, float(os.getenv("CREDIT_BALANCE_USD", "77.21")))
    except ValueError:
        return 77.21


def is_demo_mode() -> bool:
    """Return True when DEMO_MODE is explicitly enabled."""
    return os.getenv("DEMO_MODE", "false").lower() in {"1", "true", "yes"}


def get_caller_identity() -> dict[str, str]:
    """Return the active AWS IAM identity (e.g., EKS IRSA role ARN) or demo info."""
    if is_demo_mode():
        return {
            "account": "123456789012 (demo)",
            "arn": "arn:aws:sts::123456789012:assumed-role/creditguard-irsa/demo",
            "mode": "demo",
        }
    try:
        sts = boto3.client("sts")
        identity = sts.get_caller_identity()
        return {
            "account": identity.get("Account", "unknown"),
            "arn": identity.get("Arn", "unknown"),
            "mode": "live",
        }
    except (NoCredentialsError, ClientError, BotoCoreError) as exc:
        return {"account": "unavailable", "arn": str(exc), "mode": "error"}


def _extract_name_tag(tags: list[dict[str, str]] | None) -> str:
    if not tags:
        return "-"
    for tag in tags:
        if tag.get("Key") == "Name" and tag.get("Value"):
            return tag["Value"]
    return "-"


def _scan_region(region: str, snapshot_age_days: int = 30) -> tuple[list[IdleResource], str | None]:
    """Scan a single AWS region for common idle/cost-burning resources."""
    findings: list[IdleResource] = []
    try:
        ec2 = boto3.client("ec2", region_name=region)

        # 1. Unattached EBS Volumes (status == available)
        for page in ec2.get_paginator("describe_volumes").paginate(
            Filters=[{"Name": "status", "Values": ["available"]}]
        ):
            for vol in page.get("Volumes", []):
                size_gb = int(vol.get("Size", 0))
                vtype = vol.get("VolumeType", "gp3")
                rate = EBS_GB_MONTHLY_USD.get(vtype, 0.08)
                findings.append(
                    IdleResource(
                        region=region,
                        resource_type="EBS Volume",
                        resource_id=vol["VolumeId"],
                        name=_extract_name_tag(vol.get("Tags")),
                        reason=f"Unattached {size_gb} GB ({vtype})",
                        estimated_monthly_usd=round(size_gb * rate, 2),
                    )
                )

        # 2. Unassociated Elastic IPs (billed $0.005/hr when idle)
        for addr in ec2.describe_addresses().get("Addresses", []):
            if not addr.get("AssociationId"):
                findings.append(
                    IdleResource(
                        region=region,
                        resource_type="Elastic IP",
                        resource_id=addr.get("AllocationId", addr.get("PublicIp", "unknown")),
                        name=_extract_name_tag(addr.get("Tags")),
                        reason=f"Unassociated Public IP ({addr.get('PublicIp', '-')})",
                        estimated_monthly_usd=round(EIP_HOURLY_USD * HOURS_PER_MONTH, 2),
                    )
                )

        # 3. Active NAT Gateways ($0.045/hr = ~$32.85/mo even with zero traffic)
        for nat in ec2.describe_nat_gateways(
            Filter=[{"Name": "state", "Values": ["available"]}]
        ).get("NatGateways", []):
            findings.append(
                IdleResource(
                    region=region,
                    resource_type="NAT Gateway",
                    resource_id=nat["NatGatewayId"],
                    name=_extract_name_tag(nat.get("Tags")),
                    reason="Active NAT Gateway (consider public subnets for POCs)",
                    estimated_monthly_usd=round(NAT_GW_HOURLY_USD * HOURS_PER_MONTH, 2),
                )
            )

        # 4. Stopped EC2 instances still holding EBS volumes
        for page in ec2.get_paginator("describe_instances").paginate(
            Filters=[{"Name": "instance-state-name", "Values": ["stopped"]}]
        ):
            for res in page.get("Reservations", []):
                for inst in res.get("Instances", []):
                    findings.append(
                        IdleResource(
                            region=region,
                            resource_type="Stopped EC2",
                            resource_id=inst["InstanceId"],
                            name=_extract_name_tag(inst.get("Tags")),
                            reason=f"Stopped {inst.get('InstanceType', '')} (still billed for attached EBS)",
                            estimated_monthly_usd=1.60,
                        )
                    )

        # 5. Old self-owned EBS Snapshots (> snapshot_age_days)
        cutoff = datetime.now(timezone.utc) - timedelta(days=snapshot_age_days)
        for page in ec2.get_paginator("describe_snapshots").paginate(OwnerIds=["self"]):
            for snap in page.get("Snapshots", []):
                start_time = snap.get("StartTime")
                if start_time and start_time < cutoff:
                    size_gb = int(snap.get("VolumeSize", 0))
                    age_days = (datetime.now(timezone.utc) - start_time).days
                    findings.append(
                        IdleResource(
                            region=region,
                            resource_type="EBS Snapshot",
                            resource_id=snap["SnapshotId"],
                            name=_extract_name_tag(snap.get("Tags")),
                            reason=f"Snapshot is {age_days} days old ({size_gb} GB)",
                            estimated_monthly_usd=round(size_gb * SNAPSHOT_GB_MONTHLY_USD, 2),
                        )
                    )
    except (NoCredentialsError, ClientError, BotoCoreError) as exc:
        return findings, f"{region}: {exc}"

    return findings, None


def scan_idle_resources() -> dict[str, Any]:
    """Scan all configured AWS regions (or return sample data in DEMO_MODE)."""
    regions = get_scan_regions()
    if is_demo_mode():
        sample = [
            IdleResource("ap-south-1", "Elastic IP", "eipalloc-0a1b2c3d4e5f", "old-bastion-eip", "Unassociated Public IP (13.232.10.42)", 3.65),
            IdleResource("ap-south-1", "EBS Volume", "vol-09f8e7d6c5b4a321", "orphan-data-vol", "Unattached 30 GB (gp3)", 2.40),
            IdleResource("us-east-1", "NAT Gateway", "nat-0123456789abcdef0", "default-eks-nat", "Active NAT Gateway (consider public subnets for POCs)", 32.85),
            IdleResource("us-east-1", "EBS Snapshot", "snap-0fedcba987654321", "pre-upgrade-bak", "Snapshot is 47 days old (20 GB)", 1.00),
        ]
        total_waste = round(sum(item.estimated_monthly_usd for item in sample), 2)
        return {
            "mode": "demo",
            "regions_scanned": regions,
            "count": len(sample),
            "estimated_monthly_waste_usd": total_waste,
            "findings": [asdict(item) for item in sample],
            "errors": [],
        }

    all_findings: list[IdleResource] = []
    errors: list[str] = []
    for region in regions:
        region_findings, err = _scan_region(region)
        all_findings.extend(region_findings)
        if err:
            errors.append(err)

    all_findings.sort(key=lambda item: item.estimated_monthly_usd, reverse=True)
    total_waste = round(sum(item.estimated_monthly_usd for item in all_findings), 2)
    return {
        "mode": "live",
        "regions_scanned": regions,
        "count": len(all_findings),
        "estimated_monthly_waste_usd": total_waste,
        "findings": [asdict(item) for item in all_findings],
        "errors": errors,
    }


def fetch_cost_summary(days: int = 30) -> dict[str, Any]:
    """Fetch AWS Cost Explorer service breakdown for the past N days."""
    credit_balance = get_credit_balance()

    if is_demo_mode():
        services = [
            {"service": "Amazon Elastic Compute Cloud - Compute", "cost_usd": 4.82},
            {"service": "Amazon Elastic Kubernetes Service", "cost_usd": 2.40},
            {"service": "EC2 - Other (EBS & Public IPv4)", "cost_usd": 1.15},
            {"service": "Amazon Simple Storage Service", "cost_usd": 0.04},
        ]
        total_30d = round(sum(s["cost_usd"] for s in services), 2)
        daily_burn = round(total_30d / days, 3)
        runway_days = int(credit_balance / daily_burn) if daily_burn > 0 else 999
        return {
            "mode": "demo",
            "period_days": days,
            "total_cost_usd": total_30d,
            "daily_burn_usd": daily_burn,
            "credit_balance_usd": credit_balance,
            "estimated_runway_days": runway_days,
            "services": services,
            "error": None,
        }

    end_date = datetime.now(timezone.utc).date()
    start_date = end_date - timedelta(days=days)

    try:
        ce = boto3.client("ce", region_name="us-east-1")
        response = ce.get_cost_and_usage(
            TimePeriod={"Start": start_date.isoformat(), "End": end_date.isoformat()},
            Granularity="MONTHLY",
            Metrics=["UnblendedCost"],
            GroupBy=[{"Type": "DIMENSION", "Key": "SERVICE"}],
        )

        service_totals: dict[str, float] = {}
        for result in response.get("ResultsByTime", []):
            for group in result.get("Groups", []):
                name = group["Keys"][0]
                amount = float(group["Metrics"]["UnblendedCost"]["Amount"])
                if amount > 0.0001:
                    service_totals[name] = service_totals.get(name, 0.0) + amount

        services = [
            {"service": svc, "cost_usd": round(cost, 4)}
            for svc, cost in sorted(service_totals.items(), key=lambda x: x[1], reverse=True)
        ]
        total_cost = round(sum(s["cost_usd"] for s in services), 2)
        daily_burn = round(total_cost / max(days, 1), 3)
        runway_days = int(credit_balance / daily_burn) if daily_burn > 0 else 999

        return {
            "mode": "live",
            "period_days": days,
            "total_cost_usd": total_cost,
            "daily_burn_usd": daily_burn,
            "credit_balance_usd": credit_balance,
            "estimated_runway_days": runway_days,
            "services": services,
            "error": None,
        }
    except (NoCredentialsError, ClientError, BotoCoreError) as exc:
        return {
            "mode": "error",
            "period_days": days,
            "total_cost_usd": 0.0,
            "daily_burn_usd": 0.0,
            "credit_balance_usd": credit_balance,
            "estimated_runway_days": 0,
            "services": [],
            "error": str(exc),
        }
