"""Try to create one Always Free Ampere A1 instance; exit quietly when Oracle has no capacity.

Reads credentials from environment variables (GitHub Secrets). Prints no addresses or OCIDs.
"""
import os
import sys

import oci

NAME = "armax"
SHAPE = "VM.Standard.A1.Flex"
OCPUS = 2
MEMORY_GB = 12
BOOT_GB = 100
SUBNET_NAME = "subnet-20261203-1301"
OS_NAME = "Canonical Ubuntu"
OS_VERSION = "24.04"

# OCI_CONFIG is the "Configuration file preview" text from the Oracle console, pasted whole.
_pairs = dict(
    line.split("=", 1)
    for line in os.environ["OCI_CONFIG"].replace("\r", "").split("\n")
    if "=" in line
)
config = {
    "user": _pairs["user"].strip(),
    "tenancy": _pairs["tenancy"].strip(),
    "fingerprint": _pairs["fingerprint"].strip(),
    "region": _pairs["region"].strip(),
    "key_content": os.environ["OCI_PRIVATE_KEY"],
}
oci.config.validate_config(config)
compartment = config["tenancy"]

compute = oci.core.ComputeClient(config)
network = oci.core.VirtualNetworkClient(config)
identity = oci.identity.IdentityClient(config)

# 1. Stop if the server already exists (also prevents a second one).
existing = [
    i
    for i in oci.pagination.list_call_get_all_results(
        compute.list_instances, compartment, display_name=NAME
    ).data
    if i.lifecycle_state not in ("TERMINATED", "TERMINATING")
]
if existing:
    print(f"::notice title=SERVER EXISTS::DONE: an instance named {NAME} already exists ({existing[0].lifecycle_state}). Nothing to do.")
    sys.exit(0)

# 2. Look up the subnet and the newest Ubuntu 24.04 image for this shape.
subnets = [
    s
    for s in oci.pagination.list_call_get_all_results(network.list_subnets, compartment).data
    if s.display_name == SUBNET_NAME
]
if not subnets:
    print(f"ERROR: subnet {SUBNET_NAME} not found")
    sys.exit(1)
images = compute.list_images(
    compartment,
    operating_system=OS_NAME,
    operating_system_version=OS_VERSION,
    shape=SHAPE,
    sort_by="TIMECREATED",
    sort_order="DESC",
).data
images = [i for i in images if "Minimal" not in i.display_name]
if not images:
    print("ERROR: no Ubuntu 24.04 image found for the shape")
    sys.exit(1)
with open(os.path.join(os.path.dirname(__file__), "ssh_key.pub")) as f:
    ssh_key = f.read().strip()

# 3. One attempt per availability domain.
for ad in identity.list_availability_domains(compartment).data:
    short = ad.name.split(":")[-1]
    details = oci.core.models.LaunchInstanceDetails(
        availability_domain=ad.name,
        compartment_id=compartment,
        display_name=NAME,
        shape=SHAPE,
        shape_config=oci.core.models.LaunchInstanceShapeConfigDetails(
            ocpus=OCPUS, memory_in_gbs=MEMORY_GB
        ),
        source_details=oci.core.models.InstanceSourceViaImageDetails(
            image_id=images[0].id, boot_volume_size_in_gbs=BOOT_GB
        ),
        create_vnic_details=oci.core.models.CreateVnicDetails(
            subnet_id=subnets[0].id, assign_public_ip=True
        ),
        metadata={"ssh_authorized_keys": ssh_key},
    )
    try:
        compute.launch_instance(details, retry_strategy=oci.retry.NoneRetryStrategy())
    except oci.exceptions.ServiceError as e:
        if e.status == 429:
            print(f"{short}: too many requests - stopping this run")
            sys.exit(0)
        if e.status == 500 and "capacity" in (e.message or "").lower():
            print(f"{short}: out of capacity")
            continue
        print(f"{short}: ERROR {e.status} {e.code}")
        sys.exit(1)
    print(f"::notice title=SERVER CREATED::CREATED in {short}. Open the Oracle console to see the address.")
    sys.exit(0)

print("No capacity in any availability domain this round.")
