# Boots hosts/server.nix in a virtual machine (`nix build .#checks.x86_64-linux.server-vm`).
# The intent, from the ask for the agent server: it builds and starts, Infinitary
# starts, Docker runs a container, a browser test passes and a bad update goes
# back. The machine has no network beyond itself, so it joins no one's Tailscale
# or Infinitary.
{ pkgs, serverModules, username }:

let
  inherit (pkgs) lib;

  image = pkgs.dockerTools.buildImage {
    name = "probe";
    tag = "vm";
    copyToRoot = pkgs.buildEnv { name = "probe-root"; paths = [ pkgs.busybox ]; };
  };

  # The same browser build a project's Playwright downloads: an ordinary Linux
  # binary that only runs here because of programs.nix-ld.
  downloadedBrowser = pkgs.runCommand "chrome-headless-shell" {
    src = pkgs.fetchurl {
      url = "https://storage.googleapis.com/chrome-for-testing-public/159.0.8154.112/linux64/chrome-headless-shell-linux64.zip";
      hash = "sha256-aY4YLU4RREdqduFFMFenzYtKVTInD/iBOULfYgsCqAI=";
    };
    nativeBuildInputs = [ pkgs.unzip ];
  } ''
    unzip -q "$src"
    mv chrome-headless-shell-linux64 "$out"
  '';

  page = pkgs.writeText "browser-test.html" ''
    <!doctype html><title>browser test</title><button id="b">add</button><p id="out">waiting</p>
    <script>
      const button = document.getElementById("b");
      button.addEventListener("click", () => { document.getElementById("out").textContent = "clicked " + (40 + 2); });
      button.click();
    </script>
  '';
in
pkgs.testers.runNixOSTest {
  name = "agent-server";
  node.pkgsReadOnly = false;
  node.specialArgs = { inherit username; };

  nodes.server = { config, ... }: {
    imports = serverModules;

    server.hardwareReady = lib.mkForce true;
    server.sshKeys = lib.mkForce [ "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl test" ];
    server.update.window = "";
    environment.systemPackages = [ pkgs.jq ];
    hardware.enableRedistributableFirmware = lib.mkForce false;
    systemd.timers.server-update.wantedBy = lib.mkForce [ ];
    systemd.services.server-update-confirm.environment = {
      SERVER_UPDATE_DEADLINE = "120";
      SERVER_UPDATE_SETTLE = "10";
    };

    virtualisation = {
      # A disk with its own boot loader holds only the system, not the host's
      # store, so name what the test script reads.
      additionalPaths = [ image downloadedBrowser page ];
      memorySize = 6144;
      cores = 4;
      diskSize = 16384;
      useBootLoader = true;
      useEFIBoot = true;
      tpm.enable = true;
      # A firmware that measures boot, as the server's will; the test default
      # does not, and Infinitary then reports no TPM.
      efi.OVMF = (pkgs.OVMF.override { tpmSupport = true; }).fd;
    };

    # Updates to try, each built on the system under test.
    specialisation = {
      unhealthy.configuration.virtualisation.docker.enable = lib.mkForce false;
      not-ready.configuration.environment.etc."server-hardware-ready".enable = lib.mkForce false;
      unbootable.configuration.boot.kernelParams = [ "rdinit=/does-not-exist" ];
      good.configuration.environment.etc."update-marker".text = "good";
    };
  };

  testScript = ''
    import json

    UNIT = "com.getinfinitary.infinitary.run.service"

    def as_captain(command):
        return f"su - ${username} -c 'export XDG_RUNTIME_DIR=/run/user/$(id -u); {command}'"

    def current():
        return server.succeed("readlink -f /run/current-system").strip()

    def state():
        return json.loads(server.succeed("server-update status"))

    def wait_for_infinitary():
        server.wait_until_succeeds(as_captain(f"systemctl --user is-active {UNIT}"), timeout=300)
        server.wait_until_succeeds(
            as_captain("infinitary status --json") + " | jq -e '.running == true'", timeout=300
        )

    def wait_healthy():
        server.wait_for_unit("multi-user.target")
        server.wait_for_unit("sshd.service")
        server.wait_for_unit("tailscaled.service")
        server.wait_for_unit("docker.service")
        server.wait_for_unit("home-manager-${username}.service")

    def apply(system, boots=1):
        # The update reboots the machine under the shell that starts it. A system
        # that boots and fails its checks is restarted a second time.
        server.succeed(
            "systemd-run --no-block --collect --setenv=SERVER_UPDATE_DEADLINE=120 "
            f"/run/current-system/sw/bin/server-update apply {system}"
        )
        for _ in range(boots):
            server.connected = False
            server.connect()
        server.wait_for_unit("multi-user.target")
        server.wait_until_succeeds("test ! -e /var/lib/server-update/pending", timeout=600)

    server.start(allow_reboot=True)
    wait_healthy()
    base = current()
    updates = f"{base}/specialisation"

    with subtest("only key logins, and only SSH and Infinitary through the firewall"):
        sshd = server.succeed("sshd -T").lower()
        assert "passwordauthentication no" in sshd and "permitrootlogin no" in sshd, sshd
        rules = server.succeed("iptables-save; nft list ruleset 2>/dev/null || true")
        assert "47623" in rules and "tailscale0" in rules, rules

    with subtest("Infinitary starts as the first mate's home with no screen"):
        server.succeed(as_captain("infinitary start-at-boot"))
        wait_for_infinitary()
        # The connection port opens once a device is paired or a link waits. The
        # link itself is a one-use key, so it stays out of the log.
        server.wait_until_succeeds(as_captain("infinitary link >/dev/null"), timeout=120)
        server.wait_until_succeeds("ss -Hltn | grep -q :47623", timeout=120)
        server.log(server.succeed(as_captain("infinitary status")))
        unit = server.succeed(f"cat /home/${username}/.config/systemd/user/{UNIT}")
        server.log(unit)
        assert "/run/current-system/sw/bin/infinitary" in unit, unit

    with subtest("the key store Secrets needs works on a computer with no screen"):
        server.succeed("systemd-creds has-tpm2 >&2")
        # Infinitary seals in the person's own scope, with the host key and TPM.
        status, output = server.execute(as_captain(
            "echo probe | systemd-creds --user encrypt --with-key=host+tpm2 --name=probe - /tmp/probe.cred"
            " && systemd-creds --user decrypt --name=probe /tmp/probe.cred -"
        ) + " 2>&1")
        assert status == 0 and output.strip().endswith("probe"), output

    with subtest("Docker runs a container, under runc and gVisor, published locally only"):
        server.succeed("docker load -i ${image}")
        server.succeed(as_captain("docker run --rm probe:vm echo ran | grep -qx ran"))
        server.succeed("docker run --rm --runtime=runsc probe:vm dmesg | grep -q gVisor")
        server.succeed("docker network create probe-net")
        for name, network in (("plain", "bridge"), ("composed", "probe-net")):
            server.succeed(f"docker run -d --name {name} --network {network} -p 80 probe:vm sleep 300")
            published = server.succeed(f"docker port {name} 80").strip()
            assert published.startswith("127.0.0.1:"), f"{name} published on {published}"
            server.succeed(f"docker rm -f {name}")

    with subtest("virtual machines can be managed"):
        server.succeed(as_captain("virsh -c qemu:///system list"))

    with subtest("a browser test passes, with the system's browser and a downloaded one"):
        for browser in ("chromium --headless", "${downloadedBrowser}/chrome-headless-shell"):
            dom = server.succeed(as_captain(f"{browser} --disable-gpu --dump-dom file://${page}"))
            assert "clicked 42" in dom, dom

    with subtest("the first mate's record is snapshotted"):
        server.succeed("systemctl start infinitary-record-snapshot.service")
        server.succeed("ls /home/${username}/infinitary-snapshots/*/firstmate.db")

    with subtest("a system that is not filled in is refused"):
        server.fail(f"server-update apply {updates}/not-ready")
        assert current() == base and state() == {"pending": None, "rejected": []}, state()

    with subtest("an unhealthy update goes back"):
        bad = server.succeed(f"readlink -f {updates}/unhealthy").strip()
        apply(bad, boots=2)
        wait_healthy()
        assert current() == base, current()
        assert state() == {"pending": None, "rejected": [bad]}, state()
        server.succeed(f"server-update apply {bad} | grep -q skipping")

    with subtest("an update that cannot boot is left behind"):
        broken = server.succeed(f"readlink -f {updates}/unbootable").strip()
        apply(broken)
        wait_healthy()
        assert current() == base, current()
        assert broken in state()["rejected"], state()
        assert server.succeed("readlink -f /nix/var/nix/profiles/system").strip() == base

    with subtest("a good update is kept across another restart, with Infinitary back"):
        good = server.succeed(f"readlink -f {updates}/good").strip()
        apply(good)
        assert current() == good, current()
        server.shutdown()
        server.start(allow_reboot=True)
        wait_healthy()
        assert current() == good, current()
        server.succeed("grep -qx good /etc/update-marker")
        wait_for_infinitary()
  '';
}
