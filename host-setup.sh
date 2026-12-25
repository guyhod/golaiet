#!/bin/bash
# Make a new Debian machine ready to run the stack: Docker with the compose plugin, git, cloudflared, a clone of the
# repo, and the folder the dumps go to. Run on the host, as the user who will own the stack and who can
# sudo. The host has no clone yet, so the Mac sends the script over SSH:
#
#   ssh <the host's alias> "bash -s -- <the repo's HTTPS address> [folder]" < host-setup.sh
#
# The folder is where the working copy goes, ~/golaiet when not given. The repo's address is an
# argument because the repo is public and names no account in its files.
#
# Running it again is safe: each step looks first and does only what is missing. It does not write
# .env, build an image or start a container: those are section 2 of docs/ops/HOST.md, and they need
# values this script must not see.
set -eu

refuse() {
    echo "Not set up: $*" >&2
    exit 1
}

[ $# -ge 1 ] || refuse "give the repo's HTTPS address, and optionally the folder for the working copy."
repo="$1"
folder="${2:-$HOME/golaiet}"
backups="$HOME/Backups/golaiet"

. /etc/os-release
[ "${ID:-}" = "debian" ] || refuse "this is ${PRETTY_NAME:-not Debian}, and the packages below are Debian's."
sudo -n true 2>/dev/null || refuse "$USER cannot sudo without a password here."

if docker compose version >/dev/null 2>&1; then
    echo "Docker with compose is here: $(docker --version), $(docker compose version)"
else
    # Debian's own docker.io has no compose plugin (seen 2026-12-25 on Debian 12: Docker 20.10.24 and
    # "'compose' is not a docker command"), and it cannot sit beside Docker's packages, so it goes
    # first. Removing it stops whatever it runs, hence the look before.
    if command -v docker >/dev/null && [ -n "$(sudo docker ps -q)" ]; then
        refuse "containers are running under the Docker that would be replaced. Stop them first: sudo docker ps"
    fi
    echo "Installing Docker from Docker's own repository for Debian $VERSION_CODENAME"
    sudo apt-get remove -y docker.io docker-doc docker-compose podman-docker containerd runc >/dev/null 2>&1 || true
    sudo apt-get update -q
    sudo apt-get install -y -q ca-certificates curl
    sudo install -m 0755 -d /etc/apt/keyrings
    sudo curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
    sudo chmod a+r /etc/apt/keyrings/docker.asc
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian $VERSION_CODENAME stable" \
        | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
    sudo apt-get update -q
    sudo apt-get install -y -q docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
    sudo systemctl enable --now docker
    echo "Installed: $(sudo docker --version), $(sudo docker compose version)"
fi

if ! id -nG "$USER" | tr ' ' '\n' | grep -qx docker; then
    sudo usermod -aG docker "$USER"
    echo "$USER is now in the docker group: it holds from the next login."
fi

command -v git >/dev/null || sudo apt-get install -y -q git

# The tunnel to Cloudflare is the machine's, not the stack's: it carries SSH too. Only the package
# here; the service needs the tunnel's token, which this script must not see (docs/ops/HOST.md).
if command -v cloudflared >/dev/null; then
    echo "cloudflared is here: $(cloudflared --version)"
else
    sudo install -m 0755 -d /usr/share/keyrings
    curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg | sudo tee /usr/share/keyrings/cloudflare-main.gpg >/dev/null
    echo "deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main" \
        | sudo tee /etc/apt/sources.list.d/cloudflared.list >/dev/null
    sudo apt-get update -q
    sudo apt-get install -y -q cloudflared
    echo "Installed: $(cloudflared --version)"
fi

if [ -d "$folder/.git" ]; then
    echo "The working copy is here: $folder at $(git -C "$folder" rev-parse --short HEAD)"
else
    git clone "$repo" "$folder"
    echo "Cloned into $folder at $(git -C "$folder" rev-parse --short HEAD)"
fi

# Owner-only, as the dumps in it are: a dump is the whole database.
mkdir -p "$backups"
chmod 700 "$backups"

echo
echo "Ready. Next, in $folder: write .env, then section 2 of docs/ops/HOST.md;"
echo "and once, the tunnel's service: sudo cloudflared service install <the token>."
echo "Dumps go to $backups unless .env sets BACKUP_HOST_DIR."
