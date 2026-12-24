import json
import os
import re
import webbrowser
import zipfile

from common import (
    GITHUB_REPO,
    RELEASES_DIR,
    ROOT_DIR,
    load_json,
    save_json,
)

DYNAMIC_PACK_PATH = os.path.join(ROOT_DIR, "dynamicmcpack.json")
PACK_MCMETA_PATH = os.path.join(ROOT_DIR, "pack.mcmeta")

RELEASE_ITEMS = [
    "assets",
    "compatibility.md",
    "dynamicmcpack.json",
    "LICENSE",
    "pack.mcmeta",
    "pack.png",
    "README.md",
]


def normalize_version(raw_version):
    v = raw_version.strip()
    if not v:
        return ""
    if not v.lower().startswith("v"):
        v = f"v{v}"
    return v


def prompt_int(label, current_val):
    raw = input(f"{label} [{current_val}]: ").strip()
    if not raw:
        return current_val
    try:
        return int(raw)
    except ValueError:
        print(f"[-] Invalid integer '{raw}', keeping {current_val}.")
        return current_val


def update_dynamicmcpack(new_version):
    data = load_json(DYNAMIC_PACK_PATH, {})
    if "current" not in data or not isinstance(data["current"], dict):
        data["current"] = {}
    old_version = data["current"].get("version_number", "unknown")
    data["current"]["version_number"] = new_version
    save_json(DYNAMIC_PACK_PATH, data)
    print(f"[>] dynamicmcpack.json updated: {old_version} -> {new_version}")


def update_pack_mcmeta(new_version):
    if not os.path.isfile(PACK_MCMETA_PATH):
        print("[-] pack.mcmeta not found, skipping.")
        return

    with open(PACK_MCMETA_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)

    pack = data.get("pack", {})
    description = pack.get("description", [])
    pack_format = pack.get("pack_format")
    supported = pack.get("supported_formats", {})
    min_inc = supported.get("min_inclusive")
    max_inc = supported.get("max_inclusive")

    # Update pack version inside description[0] (e.g. v2.2 -> v2.3)
    if isinstance(description, list) and description:
        first_line = str(description[0])
        if re.search(r"v\d+(?:\.\d+)*", first_line):
            first_line = re.sub(r"v\d+(?:\.\d+)*", new_version, first_line, count=1)
            description[0] = first_line
            pack["description"] = description

    print("\n--- pack.mcmeta Current Settings ---")
    if isinstance(description, list) and description:
        print(f"Description line 1 : {description[0].strip()}")
    print(f"pack_format        : {pack_format}")
    if isinstance(supported, dict) and supported:
        print(f"supported_formats  : min_inclusive={min_inc}, max_inclusive={max_inc}")

    choice = input("\nDo you want to update Minecraft version / pack_format / supported_formats? (Y/N): ").strip().lower()
    if choice == "y":
        if isinstance(description, list) and description:
            mc_match = re.search(r"§a([0-9]+\.[0-9]+(?:\.[0-9]+)?)", description[0])
            current_mc = mc_match.group(1) if mc_match else ""
            if current_mc:
                new_mc = input(f"Minecraft version in description [{current_mc}]: ").strip()
                if new_mc:
                    description[0] = description[0].replace(f"§a{current_mc}", f"§a{new_mc}", 1)
                    pack["description"] = description

        if pack_format is not None:
            pack["pack_format"] = prompt_int("pack_format", pack_format)

        if isinstance(supported, dict) and supported:
            if min_inc is not None:
                supported["min_inclusive"] = prompt_int("supported_formats.min_inclusive", min_inc)
            if max_inc is not None:
                supported["max_inclusive"] = prompt_int("supported_formats.max_inclusive", max_inc)
            pack["supported_formats"] = supported

    data["pack"] = pack
    with open(PACK_MCMETA_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print("[>] pack.mcmeta updated!")


def build_release_zip(version):
    os.makedirs(RELEASES_DIR, exist_ok=True)
    zip_name = f"Effect Icons+ {version}.zip"
    zip_path = os.path.join(RELEASES_DIR, zip_name)

    file_count = 0
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for item in RELEASE_ITEMS:
            full_path = os.path.join(ROOT_DIR, item)
            if not os.path.exists(full_path):
                print(f"[!] Warning: '{item}' not found, skipping.")
                continue

            if os.path.isdir(full_path):
                for root, _, files in os.walk(full_path):
                    for fname in sorted(files):
                        abs_file = os.path.join(root, fname)
                        rel_path = os.path.relpath(abs_file, ROOT_DIR)
                        zf.write(abs_file, rel_path)
                        file_count += 1
            else:
                zf.write(full_path, item)
                file_count += 1

    size_kb = os.path.getsize(zip_path) / 1024
    print(f"\n[+] SUCCESS: Release created: {zip_path}")
    print(f"[i] Total files: {file_count} | Size: {size_kb:.1f} KB")
    return zip_path


def main():
    print("\n--------------------------------------------------")
    print(" RELEASE ZIP CREATOR")
    print("--------------------------------------------------")

    current_data = load_json(DYNAMIC_PACK_PATH, {})
    current_ver = current_data.get("current", {}).get("version_number", "v1.0")
    print(f"Current version in dynamicmcpack.json: {current_ver}")

    raw_ver = input("Enter new release version (e.g. v2.3): ").strip()
    new_version = normalize_version(raw_ver)
    if not new_version:
        print("[-] Version cannot be empty. Aborted.")
        return

    update_dynamicmcpack(new_version)
    update_pack_mcmeta(new_version)
    build_release_zip(new_version)

    open_modrinth = input("\nOpen Modrinth versions page in browser? (Y/N): ").strip().lower()
    if open_modrinth == "y":
        release_url = "https://modrinth.com/resourcepack/effect-icon-plus/versions"
        print(f"[>] Opening: {release_url}")
        webbrowser.open(release_url)


if __name__ == "__main__":
    main()
