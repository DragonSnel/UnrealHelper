#!/usr/bin/env python3
"""
UnrealHelper MCP Server v2.0
=============================
FastMCP server providing Claude with direct access to an Unreal Engine 5
project: file tree, source reading, full-text search, C++ analysis,
TODO scanner, diff tool, notes, prompts library, and built-in UE5 expert advice.

Transport: stdio (managed by Claude Desktop or the UnrealHelper GUI).
"""

import os
import json
import re
import difflib
from pathlib import Path
from datetime import datetime
from typing import Optional

from fastmcp import FastMCP

mcp = FastMCP(
    name="UnrealHelper",
    instructions=(
        "You are an expert in Unreal Engine 5 game development. "
        "Analyze projects in depth and give specific advice on architecture, "
        "Blueprint, C++, optimization, and game design. "
        "Use all available tools for a complete analysis."
    ),
)

# ─────────────────────────────────────────────────────────────────────────────
#  Paths
# ─────────────────────────────────────────────────────────────────────────────

NOTES_FILE   = Path(__file__).parent / "notes.json"
CHATS_FILE   = Path(__file__).parent / "chats.json"
PROMPTS_FILE = Path(__file__).parent / "prompts.json"

# ─────────────────────────────────────────────────────────────────────────────
#  Constants
# ─────────────────────────────────────────────────────────────────────────────

BINARY_EXTENSIONS = {
    ".uasset", ".umap", ".pak", ".ubulk", ".uexp",
    ".png", ".jpg", ".jpeg", ".tga", ".bmp", ".hdr", ".exr",
    ".wav", ".mp3", ".ogg", ".flac",
    ".fbx", ".obj", ".blend", ".ma", ".mb",
    ".exe", ".dll", ".lib", ".a", ".so", ".dylib",
    ".zip", ".rar", ".7z", ".tar", ".gz",
    ".pdf", ".psd", ".ai",
}

IGNORE_DIRS = {
    "Binaries", "Intermediate", "Saved", "DerivedDataCache",
    ".git", "__pycache__", "node_modules", ".vs", ".idea",
    "AutomationTool", "BuildGraph",
}

# ─────────────────────────────────────────────────────────────────────────────
#  Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _load_notes() -> dict:
    if NOTES_FILE.exists():
        try:
            with open(NOTES_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def _save_notes(notes: dict) -> None:
    with open(NOTES_FILE, "w", encoding="utf-8") as f:
        json.dump(notes, f, ensure_ascii=False, indent=2)


def _get_project_root() -> Path:
    config_path = Path(__file__).parent / "config.json"
    if config_path.exists():
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
                p = cfg.get("project_path", "")
                if p and Path(p).exists():
                    return Path(p)
        except Exception:
            pass
    return Path.cwd()


def _is_binary(path: Path) -> bool:
    return path.suffix.lower() in BINARY_EXTENSIONS


def _resolve_path(subpath: str) -> Path:
    root = _get_project_root()
    target = (root / subpath).resolve()
    if not str(target).startswith(str(root.resolve())):
        raise ValueError(f"Path '{subpath}' is outside the project root")
    return target


def _file_icon(path: Path) -> str:
    ext = path.suffix.lower()
    icons = {
        ".h": "🔵", ".cpp": "🔵", ".cs": "🟢",
        ".uproject": "🎮", ".uplugin": "🔌",
        ".ini": "⚙️", ".cfg": "⚙️",
        ".json": "📋", ".yaml": "📋", ".yml": "📋",
        ".md": "📝", ".txt": "📄",
        ".py": "🐍",
        ".uasset": "📦", ".umap": "🗺️",
        ".png": "🖼️", ".jpg": "🖼️", ".tga": "🖼️",
        ".fbx": "🧊", ".obj": "🧊",
    }
    return icons.get(ext, "📄")


# ─────────────────────────────────────────────────────────────────────────────
#  Tools
# ─────────────────────────────────────────────────────────────────────────────

@mcp.tool()
def list_project_structure(subpath: str = "", max_depth: int = 8, max_items: int = 2000) -> str:
    """
    Display the full file/folder tree of the Unreal project.

    Args:
        subpath:   Relative path within the project (default: project root).
        max_depth: Maximum nesting depth (default: 8).
        max_items: Maximum number of items to display (default: 2000).
    """
    try:
        target = _resolve_path(subpath)
        if not target.exists():
            return f"❌ Path not found: {subpath or '(project root)'}"
        if not target.is_dir():
            return f"❌ Not a directory: {subpath}"

        lines = [f"📁 {target.name or str(target)}/"]
        count = [0]

        def walk(path: Path, prefix: str, depth: int):
            if depth > max_depth or count[0] >= max_items:
                return
            try:
                items = sorted(path.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
            except PermissionError:
                lines.append(f"{prefix}⚠️ Access denied")
                return

            visible = [i for i in items if not (i.is_dir() and i.name in IGNORE_DIRS)]

            for i, entry in enumerate(visible):
                if count[0] >= max_items:
                    lines.append(f"{prefix}... (limit reached: {max_items} items)")
                    return
                is_last = (i == len(visible) - 1)
                connector = "└── " if is_last else "├── "
                icon = "📁" if entry.is_dir() else _file_icon(entry)
                lines.append(f"{prefix}{connector}{icon} {entry.name}")
                count[0] += 1
                if entry.is_dir():
                    ext = "    " if is_last else "│   "
                    walk(entry, prefix + ext, depth + 1)

        walk(target, "", 0)
        lines.append(f"\n📊 Total: {count[0]} items")
        return "\n".join(lines)

    except ValueError as e:
        return f"❌ Path error: {e}"
    except Exception as e:
        return f"❌ Error: {e}"


@mcp.tool()
def read_file(file_path: str, max_lines: int = 500) -> str:
    """
    Read the contents of a text file in the project.

    Args:
        file_path: Relative path to the file.
        max_lines: Maximum number of lines to return (default: 500).
    """
    try:
        target = _resolve_path(file_path)
        if not target.exists():
            return f"❌ File not found: {file_path}"
        if not target.is_file():
            return f"❌ Not a file: {file_path}"
        if _is_binary(target):
            size_kb = target.stat().st_size / 1024
            return f"⚠️ Binary file: {file_path} ({size_kb:.1f} KB) — cannot display contents."

        content = None
        for enc in ("utf-8", "utf-8-sig", "cp1251", "latin-1"):
            try:
                with open(target, "r", encoding=enc) as f:
                    content = f.readlines()
                break
            except UnicodeDecodeError:
                continue

        if content is None:
            return f"❌ Failed to decode file: {file_path}"

        total = len(content)
        truncated = total > max_lines
        header = (
            f"📄 {file_path} ({total} lines"
            + (f", showing first {max_lines}" if truncated else "")
            + ")\n"
            + "─" * 60 + "\n"
        )
        numbered = "".join(f"{i + 1:4d} │ {line}" for i, line in enumerate(content[:max_lines]))
        footer = (
            f"\n{'─' * 60}\n⚠️ File truncated. Use max_lines={total} to read the full file."
            if truncated else ""
        )
        return header + numbered + footer

    except Exception as e:
        return f"❌ Error: {e}"


@mcp.tool()
def search_in_project(query: str, file_extension: Optional[str] = None, max_results: int = 50) -> str:
    """
    Search for text across all project files.

    Args:
        query:          Search string (case-insensitive).
        file_extension: Filter by extension, e.g. cpp, h, ini (optional).
        max_results:    Maximum number of matches to return (default: 50).
    """
    try:
        root = _get_project_root()
        query_lower = query.lower()
        ext_filter = f".{file_extension.lstrip('.')}" if file_extension else None
        results = []
        files_checked = 0

        for path in root.rglob("*"):
            if any(part in IGNORE_DIRS for part in path.parts):
                continue
            if not path.is_file() or _is_binary(path):
                continue
            if ext_filter and path.suffix.lower() != ext_filter.lower():
                continue
            files_checked += 1
            try:
                with open(path, "r", encoding="utf-8", errors="ignore") as f:
                    for ln, line in enumerate(f, 1):
                        if query_lower in line.lower():
                            results.append({
                                "file": str(path.relative_to(root)),
                                "line": ln,
                                "text": line.rstrip(),
                            })
                            if len(results) >= max_results:
                                break
            except Exception:
                continue
            if len(results) >= max_results:
                break

        if not results:
            return f'🔍 "{query}" — no matches found (checked {files_checked} files).'

        lines = [
            f'🔍 "{query}" — {len(results)} match(es) across {files_checked} files\n'
            + "─" * 60
        ]
        cur = None
        for h in results:
            if h["file"] != cur:
                cur = h["file"]
                lines.append(f"\n📄 {cur}")
            lines.append(f"  {h['line']:4d} │ {h['text']}")
        return "\n".join(lines)

    except Exception as e:
        return f"❌ Error: {e}"


@mcp.tool()
def find_files_by_extension(extension: str) -> str:
    """
    Find all files with a given extension in the project.

    Args:
        extension: File extension without the dot (cpp, h, uasset, ini, etc.).
    """
    try:
        root = _get_project_root()
        ext = extension.lstrip(".").lower()
        found = []
        for path in root.rglob(f"*.{ext}"):
            if any(part in IGNORE_DIRS for part in path.parts) or not path.is_file():
                continue
            found.append((path.relative_to(root), path.stat().st_size / 1024))

        if not found:
            return f"❌ No .{ext} files found."

        found.sort(key=lambda x: str(x[0]).lower())
        total_size = sum(s for _, s in found)
        lines = [
            f"🔎 .{ext} — {len(found)} file(s) ({total_size:.1f} KB total)\n" + "─" * 60
        ]
        for rel, size in found:
            s = f"{size:.1f} KB" if size < 1024 else f"{size / 1024:.2f} MB"
            lines.append(f"  {str(rel):<70} {s:>10}")
        return "\n".join(lines)

    except Exception as e:
        return f"❌ Error: {e}"


@mcp.tool()
def get_project_info() -> str:
    """Return full information about the Unreal Engine project from its .uproject file."""
    try:
        root = _get_project_root()
        uprojects = list(root.glob("*.uproject"))
        if not uprojects:
            return f"⚠️ No .uproject file found in: {root}"

        with open(uprojects[0], "r", encoding="utf-8") as f:
            data = json.load(f)

        plugins = data.get("Plugins", [])
        enabled  = sorted(p["Name"] for p in plugins if p.get("Enabled", False))
        disabled = sorted(p["Name"] for p in plugins if not p.get("Enabled", True))
        modules  = data.get("Modules", [])

        stats = {}
        for ext in ("h", "cpp", "cs", "ini", "uasset", "umap", "py"):
            count = sum(
                1 for p in root.rglob(f"*.{ext}")
                if not any(b in p.parts for b in IGNORE_DIRS)
            )
            if count:
                stats[ext] = count

        lines = [
            "🎮 Project Information",
            "═" * 60,
            f"📁 File:        {uprojects[0].name}",
            f"📍 Path:        {root}",
            f"🔧 Engine:      {data.get('EngineAssociation', '?')}",
            f"📝 Description: {data.get('Description', 'none')}",
            "",
        ]
        if modules:
            lines.append("📦 Modules:")
            for m in modules:
                lines.append(f"  • {m.get('Name')} [{m.get('Type')}]")
            lines.append("")
        if enabled:
            lines.append(f"🔌 Enabled plugins ({len(enabled)}):")
            for p in enabled:
                lines.append(f"  ✅ {p}")
            lines.append("")
        if disabled:
            lines.append(f"🔌 Disabled plugins ({len(disabled)}):")
            for p in disabled:
                lines.append(f"  ❌ {p}")
            lines.append("")
        if stats:
            lines.append("📊 File counts:")
            names = {
                "h":      "Headers        .h",
                "cpp":    "Sources        .cpp",
                "cs":     "C# scripts     .cs",
                "ini":    "Config files   .ini",
                "uasset": "Assets         .uasset",
                "umap":   "Levels         .umap",
                "py":     "Python scripts .py",
            }
            for ext, cnt in sorted(stats.items(), key=lambda x: -x[1]):
                lines.append(f"  {names.get(ext, ext):<25} {cnt:>5}")

        return "\n".join(lines)

    except Exception as e:
        return f"❌ Error: {e}"


@mcp.tool()
def analyze_blueprint(bp_folder: str = "Content") -> str:
    """
    Analyze Blueprint/Asset files in the project — list by folder with sizes.

    Args:
        bp_folder: Folder to analyze relative to project root (default: Content).
    """
    try:
        target = _resolve_path(bp_folder)
        if not target.exists():
            return f"❌ Folder not found: {bp_folder}"

        bps = []
        for path in target.rglob("*.uasset"):
            if any(p in IGNORE_DIRS for p in path.parts):
                continue
            size_kb = path.stat().st_size / 1024
            bps.append((path.relative_to(_get_project_root()), size_kb))

        if not bps:
            return f"❌ No Blueprint/Asset files found in: {bp_folder}"

        bps.sort(key=lambda x: -x[1])
        lines = [
            f"📦 Blueprint/Asset analysis: {bp_folder}",
            f"Found: {len(bps)} file(s)\n" + "─" * 60,
        ]

        by_folder: dict = {}
        for rel, size in bps:
            folder = str(rel.parent)
            by_folder.setdefault(folder, []).append((rel.name, size))

        for folder, files in sorted(by_folder.items()):
            total = sum(s for _, s in files)
            lines.append(f"\n📁 {folder}/ ({len(files)} files, {total:.1f} KB)")
            for name, size in sorted(files, key=lambda x: -x[1]):
                lines.append(f"  📦 {name:<50} {size:>8.1f} KB")

        return "\n".join(lines)

    except Exception as e:
        return f"❌ Error: {e}"


@mcp.tool()
def add_note(mechanic: str, note: str) -> str:
    """
    Save a note about a mechanic or task.

    Args:
        mechanic: Category name (e.g. "inventory", "AI", "performance").
        note:     Note text to save.
    """
    try:
        notes = _load_notes()
        ts = datetime.now().strftime("%Y-%m-%d %H:%M")
        notes.setdefault(mechanic, []).append({"time": ts, "text": note})
        _save_notes(notes)
        return f"✅ Note saved [{mechanic}]: {note}"
    except Exception as e:
        return f"❌ Error: {e}"


@mcp.tool()
def list_notes() -> str:
    """Show all saved project notes."""
    try:
        notes = _load_notes()
        if not notes:
            return "📓 No notes saved yet."
        total = sum(len(v) for v in notes.values())
        lines = [f"📓 Notes ({total} total)\n{'═' * 60}"]
        for mechanic, entries in sorted(notes.items()):
            lines.append(f"\n🔧 {mechanic}")
            for e in entries:
                lines.append(f"  [{e['time']}] {e['text']}")
        return "\n".join(lines)
    except Exception as e:
        return f"❌ Error: {e}"


@mcp.tool()
def get_ue5_advice(topic: str) -> str:
    """
    Get expert built-in advice on Unreal Engine 5 development topics.

    Args:
        topic: Topic name — e.g. "inventory", "AI", "optimization", "network".
    """
    advice_db = {
        "inventory": """
🎒 INVENTORY SYSTEM in UE5 — Best Practices

ARCHITECTURE:
• Use ActorComponent (UInventoryComponent) — keep Character lean
• Store item data in a DataTable (FItemData struct)
• For stacks use TArray<FItemSlot> where FItemSlot = {DataRowName, Quantity}
• ItemData should contain: ID, DisplayName, Icon, Weight, MaxStack, ItemClass

BLUEPRINT vs C++:
• Core logic (add/remove/move/swap) → C++ UInventoryComponent
• UI slots and drag-drop → Blueprint (WBP_InventorySlot)
• Saving → USaveGame with serialization of the slot array

OPTIMIZATION:
• Never store UTexture2D directly in DataTable — use TSoftObjectPtr<UTexture2D>
• Lazy-load icons via AsyncLoadAsset
• Use widget pooling for large inventories

COMMON MISTAKES:
• ❌ Storing items as world Actors
• ❌ Implementing inventory logic inside the Character Blueprint
• ✅ Component-based architecture + DataTable-driven data
""",
        "optimization": """
⚡ OPTIMIZATION in UE5 — Key Techniques

NANITE (Geometry):
• Enable only for high-poly static meshes (>100k tris)
• Do not use on moving objects with collision
• Profile with: stat nanite

LUMEN (Lighting):
• Hardware Lumen = higher quality, requires RTX
• Software Lumen = better compatibility, higher CPU cost
• Tune Lumen Scene Detail for distance/quality tradeoff
• Use Indirect Lighting Cache for fully static objects

CULLING & LOD:
• Configure Cull Distance Volumes for large scenes
• Use HLOD (Hierarchical LOD) for open worlds
• Use Instanced Static Mesh (ISM/HISM) for repeated geometry

CPU:
• Profile with: stat unit, stat game
• Minimize Tick() — prefer Timers and event-driven logic
• Offload heavy work to Async Tasks

MEMORY:
• Stream assets via Primary Asset Labels
• Inspect memory usage: Window > Statistics
""",

        "network": """
🌐 NETWORKING in UE5 — Replication Guide

FUNDAMENTALS:
• Server is authoritative — all game logic runs on the server
• Clients only send RPCs (input/requests), never modify state directly
• Mark replicated variables with UPROPERTY(Replicated) or ReplicatedUsing=

ACTOR REPLICATION:
• Set bReplicates = true in constructor
• Override GetLifetimeReplicatedProps():
    DOREPLIFETIME(AMyActor, Health);
    DOREPLIFETIME_CONDITION(AMyActor, Ammo, COND_OwnerOnly);

RPCs:
• Server RPC  → UFUNCTION(Server, Reliable)    — client calls, runs on server
• Client RPC  → UFUNCTION(Client, Reliable)    — server calls, runs on owning client
• Multicast   → UFUNCTION(NetMulticast, Unreliable) — server calls, runs on all

PERFORMANCE:
• Minimize replicated variables — use NetUpdateFrequency wisely
• Use FastArraySerializer for replicated arrays (TArray)
• Avoid Multicast for frequent events — use RepNotify instead

COMMON MISTAKES:
• ❌ Trusting client input directly
• ❌ Replicating every property
• ✅ Only replicate state that other clients need to see
""",
        "save": """
💾 SAVE SYSTEM in UE5 — Best Practices

ARCHITECTURE:
• Create a class inheriting USaveGame (e.g. UMyGameSave)
• Store only serializable data: primitives, FStrings, TArrays, structs
• Never store UObject* or AActor* references directly

SAVING:
    UMyGameSave* SaveObj = Cast<UMyGameSave>(UGameplayStatics::CreateSaveGameObject(...));
    SaveObj->PlayerHealth = Health;
    UGameplayStatics::SaveGameToSlot(SaveObj, SlotName, 0);

LOADING:
    if (UGameplayStatics::DoesSaveGameExist(SlotName, 0)) {
        auto* Save = Cast<UMyGameSave>(UGameplayStatics::LoadGameFromSlot(SlotName, 0));
    }

WHAT TO SAVE:
• Player progress, inventory, settings, unlocked levels
• World state → use a TMap<FName, FActorSaveData> keyed by actor tag

VERSIONING:
• Add a SaveVersion int to your SaveGame class
• On load, migrate old saves before applying data

ASYNC SAVE (UE 5.1+):
• Use AsyncSaveGameToSlot / AsyncLoadGameFromSlot to avoid hitches
""",
        "ui": """
🖥️ UI / UMG in UE5 — Architecture

WIDGET HIERARCHY:
• HUD → creates and owns top-level widgets (health bar, minimap, crosshair)
• Do NOT put game logic in widgets — widgets are pure presentation
• Use ViewModel pattern: C++ exposes data, Blueprint widget reads it

BINDING PATTERNS:
• ❌ Property bindings (tick every frame) — avoid for anything non-trivial
• ✅ Event-driven: broadcast delegates from components, update widget on event
    // In component:
    DECLARE_DYNAMIC_MULTICAST_DELEGATE_OneParam(FOnHealthChanged, float, NewHealth);
    UPROPERTY(BlueprintAssignable) FOnHealthChanged OnHealthChanged;

COMMON WIDGETS:
• Use UCommonUI plugin for input-agnostic UI (PC + gamepad)
• Use UListView / UTileView for large dynamic lists (widget pooling built-in)
• Avoid Canvas Panel for complex layouts — prefer overlays + size boxes

PERFORMANCE:
• Invalidation Box — cache static widget subtrees
• Set Visibility to Hidden (not Collapsed) for frequently toggled widgets
• Profile with: Widget Reflector (Editor > Tools)
""",
        "physics": """
⚙️ PHYSICS in UE5 — Chaos Physics

BASICS:
• Enable physics: SimulatePhysics = true on UPrimitiveComponent
• Set Mass, LinearDamping, AngularDamping on the component
• Use PhysicsHandle for grabbing/carrying objects

CHAOS (UE 5.0+):
• Chaos replaces PhysX as the default physics engine
• Use Geometry Collections for destructible meshes (Fracture Tool)
• Field System for force/velocity/sleep fields

COLLISION:
• Collision presets define ObjectType + responses
• Use Trace Channels for custom raycasts
• Overlap vs Block: Overlap fires event, Block stops movement

VEHICLES (ChaosVehicles plugin):
• UChaosVehicleMovementComponent for wheeled vehicles
• Configure wheels in WheelSetup array
• Use PhysicsMaterial to tune friction per surface type

PERFORMANCE:
• Disable physics on hidden/distant actors
• Use Sleep thresholds (SleepLinearVelocity, SleepAngularVelocity)
• Avoid small/thin collision meshes — they cause instability
• Profile: p.chaos.DebugDraw 1
""",
        "gas": """
⚡ GAMEPLAY ABILITY SYSTEM (GAS) — Overview

CORE CONCEPTS:
• AbilitySystemComponent (ASC) — lives on Character or PlayerState
• GameplayAbility (GA) — a single ability (dash, shoot, heal)
• GameplayEffect (GE) — modifies Attributes (damage, buff, debuff)
• GameplayAttribute — a float value tracked by the ASC (Health, Stamina)
• GameplayTag — hierarchical labels (State.Dead, Ability.Shooting)

SETUP:
1. Add UAbilitySystemComponent to your Character
2. Create UAttributeSet subclass with Health, Mana, etc.
3. Implement IAbilitySystemInterface on Character
4. Grant abilities with GiveAbility() on the server

ACTIVATING ABILITIES:
    ASC->TryActivateAbilityByClass(UGA_Dash::StaticClass());

GAMEPLAY EFFECTS:
• Instant — apply once (deal damage)
• Duration — timed buff (speed boost 5s)
• Infinite — permanent until manually removed (passive regen)

WHEN TO USE GAS:
• ✅ Complex ability systems, RPGs, hero shooters
• ✅ Multiplayer games with status effects and buffs
• ❌ Simple single-player games — overhead is not worth it
""",
        "ai": """
🤖 AI in UE5 — Architecture and Tips

BEHAVIOR TREE (complex AI):
• AIController → BehaviorTree → BlackBoard
• Services: update BlackBoard each frame (e.g. CanSeePlayer)
• Tasks: atomic actions (MoveTo, Attack, PlayMontage)
• Decorators: conditions (IsPlayerVisible, HasAmmo)

EQS (Environment Query System):
• Use for spatial queries: cover spots, flanking, patrol points
• Tests: Dot (direction), Distance, Trace (line of sight)

PERCEPTION:
• Add UAIPerceptionComponent to AIController
• Configure sight/hearing via UAISenseConfig_Sight / _Hearing
• Use OnTargetPerceptionUpdated as the main callback

STATE TREE (UE 5.3+):
• Good alternative to BehaviorTree for simpler NPCs
• Ideal for characters with a small number of states

PERFORMANCE:
• Throttle AIController ticks (AISystem.MaxSimultaneousCount)
• Use AI LOD — simplify logic for distant enemies
• Use Navigation Invokers instead of full-world NavMesh on large maps
""",
    }

    topic_lower = topic.lower()
    for key, advice in advice_db.items():
        if key in topic_lower:
            return advice

    return f"""
💡 Advice on: "{topic}"

No built-in entry for this topic. Use the project tools for deeper analysis:
  • list_project_structure — inspect the current architecture
  • search_in_project      — find existing code related to the topic
  • read_file              — study specific source files

General UE5 principles:
  • Prefer composition (Components) over deep inheritance
  • Data-driven design: DataTable, DataAsset, PrimaryDataAsset
  • Separate logic (C++) from presentation (Blueprint / UMG)
  • Use GameplayAbilitySystem (GAS) for complex gameplay mechanics
  • Prefer event-driven architecture: Delegates, Event Dispatchers, GameplayTags
"""


# ─────────────────────────────────────────────────────────────────────────────
#  C++ Analysis tools
# ─────────────────────────────────────────────────────────────────────────────

@mcp.tool()
def analyze_cpp_file(file_path: str) -> str:
    """
    Analyze a C++ source file: extract classes, functions, includes, and
    UCLASS/UPROPERTY/UFUNCTION macros.

    Args:
        file_path: Relative path to a .h or .cpp file.
    """
    try:
        target = _resolve_path(file_path)
        if not target.exists():
            return f"❌ File not found: {file_path}"
        if target.suffix.lower() not in (".h", ".cpp", ".cc", ".cxx"):
            return f"⚠️ Not a C++ file: {file_path}"

        with open(target, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        lines = content.splitlines()

        includes   = [l.strip() for l in lines if l.strip().startswith("#include")]
        classes    = re.findall(r"^(?:class|struct)\s+([A-Z_][A-Z0-9_]*\s+)?(\w+)", content, re.MULTILINE)
        functions  = re.findall(r"^\s*(?:virtual\s+|static\s+|inline\s+|FORCEINLINE\s+)*[\w:<>*&]+\s+(\w+)\s*\(", content, re.MULTILINE)
        uclasses   = re.findall(r"UCLASS\([^)]*\)", content)
        uprops     = re.findall(r"UPROPERTY\([^)]*\)\s*\n\s*[\w<>*\s]+\s+(\w+)\s*[;{=]", content)
        ufuncs     = re.findall(r"UFUNCTION\([^)]*\)\s*\n\s*[\w<>*\s]+\s+(\w+)\s*\(", content)
        todos      = [(i + 1, l.strip()) for i, l in enumerate(lines)
                      if re.search(r"TODO|FIXME|HACK|XXX|BUG", l, re.IGNORECASE)]

        out = [
            f"🔵 C++ Analysis: {file_path}",
            f"   Lines: {len(lines)}   Includes: {len(includes)}",
            "═" * 60,
        ]

        if uclasses:
            out.append(f"\n🎮 UE Macros — UCLASS ({len(uclasses)})")
            for u in uclasses[:10]:
                out.append(f"  {u}")

        if classes:
            out.append(f"\n📦 Classes / Structs ({len(classes)})")
            for spec, name in classes[:20]:
                out.append(f"  {'struct' if not spec.strip() else 'class':6}  {name}")

        if ufuncs:
            out.append(f"\n⚡ UFUNCTION ({len(ufuncs)})")
            for fn in ufuncs[:20]:
                out.append(f"  {fn}()")

        if uprops:
            out.append(f"\n🔧 UPROPERTY ({len(uprops)})")
            for p in uprops[:20]:
                out.append(f"  {p}")

        # regular functions (skip constructors / noise)
        skip = {c[1] for c in classes} | {"if", "for", "while", "switch"}
        real_funcs = [f for f in functions if f not in skip]
        if real_funcs:
            out.append(f"\n🔩 Functions ({len(real_funcs)})")
            for fn in real_funcs[:30]:
                out.append(f"  {fn}()")

        if includes:
            out.append(f"\n📎 Includes ({len(includes)})")
            for inc in includes[:20]:
                out.append(f"  {inc}")

        if todos:
            out.append(f"\n⚠️  TODO / FIXME ({len(todos)})")
            for ln, text in todos:
                out.append(f"  {ln:4d} │ {text}")

        return "\n".join(out)

    except Exception as e:
        return f"❌ Error: {e}"


@mcp.tool()
def scan_cpp_dependencies(subpath: str = "Source") -> str:
    """
    Scan C++ source files and build an include-dependency summary for the project.

    Args:
        subpath: Folder to scan (default: Source).
    """
    try:
        target = _resolve_path(subpath)
        if not target.exists():
            return f"❌ Folder not found: {subpath}"

        dep_map: dict[str, list[str]] = {}
        for path in target.rglob("*.h"):
            if any(p in IGNORE_DIRS for p in path.parts):
                continue
            key = str(path.relative_to(_get_project_root()))
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                incs = re.findall(r'#include\s+"([^"]+)"', f.read())
            if incs:
                dep_map[key] = incs

        if not dep_map:
            return f"❌ No .h files with local includes found in: {subpath}"

        # most-included files
        counter: dict[str, int] = {}
        for deps in dep_map.values():
            for d in deps:
                counter[d] = counter.get(d, 0) + 1
        top = sorted(counter.items(), key=lambda x: -x[1])[:15]

        lines = [
            f"📎 C++ Dependency Scan: {subpath}",
            f"Headers scanned: {len(dep_map)}",
            "═" * 60,
            "\n🔝 Most-included headers:",
        ]
        for name, cnt in top:
            lines.append(f"  {cnt:3d}×  {name}")

        lines.append(f"\n📋 Files with most dependencies:")
        heavy = sorted(dep_map.items(), key=lambda x: -len(x[1]))[:10]
        for fname, deps in heavy:
            lines.append(f"  {len(deps):3d} deps  {fname}")

        return "\n".join(lines)

    except Exception as e:
        return f"❌ Error: {e}"


# ─────────────────────────────────────────────────────────────────────────────
#  TODO / FIXME scanner
# ─────────────────────────────────────────────────────────────────────────────

@mcp.tool()
def scan_todos(subpath: str = "", tags: str = "TODO,FIXME,HACK,XXX,BUG") -> str:
    """
    Scan all text files in the project for TODO/FIXME/HACK comments.

    Args:
        subpath: Relative path to scan (default: whole project).
        tags:    Comma-separated list of tags to find (default: TODO,FIXME,HACK,XXX,BUG).
    """
    try:
        root = _get_project_root()
        target = _resolve_path(subpath) if subpath else root
        tag_list = [t.strip().upper() for t in tags.split(",") if t.strip()]
        pattern = re.compile(r"\b(" + "|".join(re.escape(t) for t in tag_list) + r")\b[:\s]*(.*)", re.IGNORECASE)

        results: dict[str, list[tuple[int, str, str]]] = {}
        files_checked = 0

        for path in target.rglob("*"):
            if any(p in IGNORE_DIRS for p in path.parts):
                continue
            if not path.is_file() or _is_binary(path):
                continue
            files_checked += 1
            try:
                with open(path, "r", encoding="utf-8", errors="ignore") as f:
                    for ln, line in enumerate(f, 1):
                        m = pattern.search(line)
                        if m:
                            rel = str(path.relative_to(root))
                            results.setdefault(rel, []).append((ln, m.group(1).upper(), m.group(2).strip()))
            except Exception:
                continue

        if not results:
            return f"✅ No {'/'.join(tag_list)} comments found (checked {files_checked} files)."

        total = sum(len(v) for v in results.values())
        lines = [
            f"⚠️  Found {total} comment(s) across {len(results)} file(s)  [checked {files_checked}]",
            "═" * 60,
        ]
        tag_counts: dict[str, int] = {}
        for entries in results.values():
            for _, tag, _ in entries:
                tag_counts[tag] = tag_counts.get(tag, 0) + 1
        for tag, cnt in sorted(tag_counts.items(), key=lambda x: -x[1]):
            lines.append(f"  {tag:<8} {cnt}")

        lines.append("")
        for fname, entries in sorted(results.items()):
            lines.append(f"\n📄 {fname}")
            for ln, tag, text in entries:
                lines.append(f"  {ln:4d} │ [{tag}] {text}")

        return "\n".join(lines)

    except Exception as e:
        return f"❌ Error: {e}"


# ─────────────────────────────────────────────────────────────────────────────
#  Diff tool
# ─────────────────────────────────────────────────────────────────────────────

@mcp.tool()
def diff_files(file_a: str, file_b: str, context_lines: int = 3) -> str:
    """
    Show a unified diff between two text files in the project.

    Args:
        file_a:        Relative path to the first file.
        file_b:        Relative path to the second file.
        context_lines: Lines of context around each change (default: 3).
    """
    try:
        path_a = _resolve_path(file_a)
        path_b = _resolve_path(file_b)
        for p, label in ((path_a, file_a), (path_b, file_b)):
            if not p.exists():
                return f"❌ File not found: {label}"
            if _is_binary(p):
                return f"⚠️ Binary file, cannot diff: {label}"

        with open(path_a, "r", encoding="utf-8", errors="ignore") as f:
            lines_a = f.readlines()
        with open(path_b, "r", encoding="utf-8", errors="ignore") as f:
            lines_b = f.readlines()

        diff = list(difflib.unified_diff(
            lines_a, lines_b,
            fromfile=file_a, tofile=file_b,
            n=context_lines,
        ))

        if not diff:
            return f"✅ Files are identical: {file_a}  ↔  {file_b}"

        added   = sum(1 for l in diff if l.startswith("+") and not l.startswith("+++"))
        removed = sum(1 for l in diff if l.startswith("-") and not l.startswith("---"))
        header = (
            f"📊 Diff: {file_a}  ↔  {file_b}\n"
            f"   +{added} lines added   -{removed} lines removed\n"
            + "─" * 60 + "\n"
        )
        return header + "".join(diff)

    except Exception as e:
        return f"❌ Error: {e}"


# ─────────────────────────────────────────────────────────────────────────────
#  Prompts library
# ─────────────────────────────────────────────────────────────────────────────

def _load_prompts() -> dict:
    if PROMPTS_FILE.exists():
        try:
            with open(PROMPTS_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    # Seed with built-in useful prompts
    return {
        "review_character": {
            "title": "Review Character class",
            "text": "Read the file {file} and review the Character class: architecture, UE5 best practices, potential bugs, performance issues. Give concrete improvement suggestions.",
        },
        "explain_file": {
            "title": "Explain a source file",
            "text": "Read the file {file}. Explain what it does, how it fits into the project architecture, and list the key functions with their responsibilities.",
        },
        "find_performance": {
            "title": "Find performance issues",
            "text": "Search the project for common UE5 performance anti-patterns: Tick() on every actor, per-frame GC allocations, blocking calls on game thread, missing LOD setup.",
        },
        "audit_blueprints": {
            "title": "Audit Blueprint assets",
            "text": "Run analyze_blueprint on the Content folder. For each sub-folder summarize what systems are implemented there and flag unusually large assets.",
        },
        "full_project_report": {
            "title": "Full project report",
            "text": "1) Call get_project_info. 2) Call list_project_structure. 3) Call scan_todos. 4) Summarize: project size, active systems, open tasks, and top 3 recommended improvements.",
        },
    }


def _save_prompts(prompts: dict) -> None:
    with open(PROMPTS_FILE, "w", encoding="utf-8") as f:
        json.dump(prompts, f, ensure_ascii=False, indent=2)


@mcp.tool()
def list_prompts() -> str:
    """Show all saved prompt templates."""
    prompts = _load_prompts()
    if not prompts:
        return "📋 No prompts saved."
    lines = [f"📋 Prompt Templates ({len(prompts)})\n{'═' * 60}"]
    for key, p in sorted(prompts.items()):
        lines.append(f"\n🔑 {key}")
        lines.append(f"   {p['title']}")
        lines.append(f"   {p['text'][:120]}{'...' if len(p['text']) > 120 else ''}")
    return "\n".join(lines)


@mcp.tool()
def get_prompt(key: str, file: str = "") -> str:
    """
    Retrieve a prompt template by key and optionally fill in {file} placeholder.

    Args:
        key:  Prompt key from list_prompts.
        file: Optional file path to substitute into the template.
    """
    prompts = _load_prompts()
    p = prompts.get(key)
    if not p:
        available = ", ".join(prompts.keys())
        return f"❌ Prompt '{key}' not found. Available: {available}"
    text = p["text"].replace("{file}", file) if file else p["text"]
    return f"📋 {p['title']}\n{'─' * 60}\n{text}"


@mcp.tool()
def save_prompt(key: str, title: str, text: str) -> str:
    """
    Save a new prompt template or overwrite an existing one.

    Args:
        key:   Short identifier (e.g. 'review_inventory').
        title: Human-readable title.
        text:  Prompt text. Use {file} as a placeholder for a file path.
    """
    try:
        prompts = _load_prompts()
        action = "updated" if key in prompts else "saved"
        prompts[key] = {"title": title, "text": text}
        _save_prompts(prompts)
        return f"✅ Prompt {action}: [{key}] {title}"
    except Exception as e:
        return f"❌ Error: {e}"


@mcp.tool()
def delete_prompt(key: str) -> str:
    """
    Delete a prompt template by key.

    Args:
        key: Prompt key to delete.
    """
    try:
        prompts = _load_prompts()
        if key not in prompts:
            return f"❌ Prompt '{key}' not found."
        del prompts[key]
        _save_prompts(prompts)
        return f"✅ Prompt deleted: {key}"
    except Exception as e:
        return f"❌ Error: {e}"


# ─────────────────────────────────────────────────────────────────────────────
#  Entry point
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse
    import socket

    parser = argparse.ArgumentParser(description="UnrealHelper MCP Server")
    parser.add_argument(
        "--transport", choices=["stdio", "http"], default="http",
        help="'http' for GUI use (default), 'stdio' for Claude Desktop",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    if args.transport == "stdio":
        mcp.run()
    else:
        print(f"[UnrealHelper] Starting HTTP server on {args.host}:{args.port}", flush=True)
        mcp.run(transport="streamable-http", host=args.host, port=args.port)



#Created by DragonSnel