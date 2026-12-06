#!/usr/bin/env python3
"""Backfill crisp short_description (and fix generic/SEC Form D company metadata) in venture.sqlite3."""

import argparse
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import venture_service as vs

VERIFIED_UPDATES = {
    "discovery-loop": {
        "short_description": "Recursive self-improving AI lab for scientific discovery",
        "description": "Discovery Loop is an AI research lab founded by Jeff Dean and former Google leaders developing recursive self-improving AI systems to automate scientific and engineering discovery.",
        "sector": "AI & Software",
    },
    "noetive-ai": {
        "short_description": "Agentic physical AI and sensors for industrial operations",
        "description": "Noetive AI builds agentic software and multimodal spatial sensing hardware pods to capture operational intelligence and optimize workflows across manufacturing, logistics, construction, and energy.",
        "sector": "Robotics & Physical AI",
    },
    "memverge": {
        "short_description": "AI memory layer and GPU compute infrastructure software",
        "description": "MemVerge develops AI memory and enterprise compute infrastructure software, including MemMachine and Memory Machine AI, to give AI agents persistent context and optimize GPU and CXL memory utilization.",
        "sector": "AI Infrastructure",
    },
    "casp-aid": {
        "short_description": "Small-molecule neuroprotective therapeutics for Alzheimer's",
        "description": "Casp-Aid is a clinical-stage biotech company developing oral small-molecule inhibitors targeting the NLRP1-Caspase-1-Caspase-6 pathway to preserve synapses and treat Alzheimer's disease.",
        "sector": "Bio & Health",
    },
    "dots": {
        "short_description": "Automated global IT procurement and device lifecycle platform",
        "description": "Dots provides an automated IT logistics and asset management platform that integrates with HR and IT systems to procure, ship, track, wipe, and recover corporate hardware for distributed workforces.",
        "sector": "Enterprise SaaS",
    },
    "twilight": {
        "short_description": "Institutional blockchain rails for tokenized cash & collateral",
        "description": "Twilight builds APIs and SDKs that enable banks and financial institutions to move cash, credit, and tokenized collateral between legacy payment rails and public or private blockchains with regulatory privacy controls.",
        "sector": "Fintech",
    },
    "neuranova": {
        "short_description": "Portable non-invasive brain-monitoring helmet for stroke triage",
        "description": "NeuraNova develops portable, non-invasive neurotechnology, including its FDA-cleared STEDI bioimpedance brain-monitoring helmet, to assess cerebral fluid asymmetry during stroke and neurological evaluations.",
        "sector": "Bio & Health",
    },
    "anubal": {
        "short_description": "Laser-driven inertial fusion and high-energy laser systems",
        "description": "Anubal develops laser-driven inertial confinement nuclear fusion technology alongside high-energy laser systems for defense, semiconductor, and advanced manufacturing applications.",
        "sector": "Climate & Industry",
    },
    "bionomic": {
        "short_description": "Biologically derived crop protection against soil fungi",
        "description": "Bionomic develops non-living, biologically derived crop protection molecules that target soil-borne fungal pathogens like Fusarium and Rhizoctonia as sustainable alternatives to chemical fungicides.",
        "sector": "Climate & Industry",
    },
    "terrafirma": {
        "short_description": "Remote-operated autonomous heavy machinery for earthworks",
        "description": "TerraFirma operates as a robotic earthworks contractor that deploys semi-autonomous excavators, bulldozers, and loaders supervised remotely from a centralized command center.",
        "sector": "Robotics & Physical AI",
    },
    "catalym": {
        "short_description": "GDF-15 antibody therapies for solid tumors and cachexia",
        "description": "CatalYm is a clinical-stage oncology company developing visugromab, a GDF-15-neutralizing monoclonal antibody designed to overcome checkpoint inhibitor resistance in solid tumors and treat cancer-associated cachexia.",
        "sector": "Bio & Health",
    },
    "augment": {
        "short_description": "Agentic AI teammate for freight and wholesale operations",
        "description": "Augment builds an agentic AI platform centered on its AI teammate Augie to automate freight quoting, load booking, order processing, and carrier communications for logistics and wholesale distribution teams.",
        "sector": "Commerce & Logistics",
    },
    "outset": {
        "short_description": "AI-moderated customer interviews and digital-twin research",
        "description": "Outset offers an AI-native customer research platform that conducts AI-moderated user interviews, usability tests, and digital-twin simulations across dozens of languages.",
        "sector": "Enterprise SaaS",
    },
    "relief-cardiovascular": {
        "short_description": "Smart transcatheter implant for heart failure congestion",
        "description": "Relief Cardiovascular develops the Relief System, a transcatheter smart implant and sensor placed in the inferior vena cava to monitor hemodynamics and modulate venous flow for heart failure patients.",
        "sector": "Bio & Health",
    },
    "reonic": {
        "short_description": "AI operating system for solar and clean-energy installers",
        "description": "Reonic provides an AI-powered software platform that automates quoting, technical system design, field documentation, and back-office operations for solar, battery, heat pump, and EV charger installers.",
        "sector": "Climate & Industry",
    },
    "mint-security": {
        "short_description": "Runtime security and monitoring for enterprise AI agents",
        "description": "Mint Security provides a cybersecurity platform that discovers, monitors, and enforces runtime controls on enterprise AI agents across endpoints, cloud environments, and SaaS applications.",
        "sector": "Cybersecurity",
    },
    "legion-health": {
        "short_description": "AI-native virtual psychiatry clinic and care platform",
        "description": "Legion Health operates an insurance-covered virtual psychiatry practice powered by its Northstar agentic care platform integrating EHR, scheduling, billing, and AI-assisted clinical workflows.",
        "sector": "Bio & Health",
    },
    "active-surfaces": {
        "short_description": "Ultralight flexible peel-and-stick commercial solar modules",
        "description": "Active Surfaces manufactures ultralight, flexible peel-and-stick solar modules that bond directly onto commercial roofs and structures incapable of supporting conventional heavy glass panels.",
        "sector": "Climate & Industry",
    },
    "coflo-medical": {
        "short_description": "Fluid-sheath needle tech for high-viscosity biologic injections",
        "description": "CoFlo Medical develops a fluid-dynamics drug delivery technology that surrounds viscous biologic medicines with a microscopic low-viscosity sheath inside the needle to reduce injection force over 100-fold.",
        "sector": "Bio & Health",
    },
    "neurava": {
        "short_description": "AI wearable monitoring seizures and SUDEP risk",
        "description": "Neurava develops an AI-powered, multimodal wearable platform to track convulsive seizures and cardiorespiratory dysfunction while helping stratify SUDEP risk for epilepsy patients.",
        "sector": "Bio & Health",
    },
    "os-benefits": {
        "short_description": "Portable health insurance and benefits for deskless workers",
        "description": "OS Benefits provides a membership-based platform combining portable, ACA-compliant health insurance, wellness perks, administration, and payments tailored for hospitality and deskless workers.",
        "sector": "Fintech",
    },
    "caelus-space": {
        "short_description": "Satellite AI detecting millimeter ground and structural shifts",
        "description": "Caelus Space uses AI models and commercial satellite imagery to measure millimeter-scale ground and structural movements, helping insurers and infrastructure operators predict geotechnical failures.",
        "sector": "Defense & Space",
    },
    "blunom": {
        "short_description": "Sovereign AI control plane with routing and security firewall",
        "description": "Blunom builds a sovereign enterprise AI operating system offering model-agnostic routing across 350+ models, an inline AI security firewall, and TokenOps cost governance across private clouds and on-premises environments.",
        "sector": "AI Infrastructure",
    },
    "raison": {
        "short_description": "Workplace AI adoption and in-app coaching platform",
        "description": "Paris-based platform embedding daily AI workshops, an in-app Socrate coaching agent, and productivity analytics directly into Slack and Microsoft Teams to drive enterprise AI adoption.",
        "sector": "Enterprise SaaS",
    },
    "sones": {
        "short_description": "Multiplayer autonomous personal AI agent across messaging",
        "description": "London-based startup building autonomous personal AI agents with agent-to-agent coordination that execute bookings, negotiations, and phone calls across iMessage, WhatsApp, email, and calendars.",
        "sector": "AI & Software",
    },
    "kepler-communications": {
        "short_description": "Optical relay satellites and on-orbit space computing",
        "description": "Toronto-based space infrastructure company building optical data-relay satellite constellations and on-orbit computing capabilities for real-time commercial and government space communications.",
        "sector": "Defense & Space",
    },
    "vdyne": {
        "short_description": "Transcatheter tricuspid heart valve replacement system",
        "description": "Minnesota-based medical device startup developing the TriNova transcatheter tricuspid valve replacement system to treat structural heart disease.",
        "sector": "Bio & Health",
    },
    "quandela": {
        "short_description": "Photonic quantum processors and fault-tolerant systems",
        "description": "French quantum computing company developing photonic quantum processors and semiconductor light-source hardware aimed at fault-tolerant quantum computing.",
        "sector": "AI Infrastructure",
    },
    "tacit": {
        "short_description": "Silent speech interface embedded in wearable headphones",
        "description": "San Francisco-based startup developing a wearable silent speech interface that uses low-power radio sensors and AI in headphones to translate mouthed movements into text or commands.",
        "sector": "AI & Software",
    },
    "petual": {
        "short_description": "AI agents automating internal audit and SOX testing",
        "description": "San Francisco-based startup building AI agents that automate evidence collection, control testing, and workpaper preparation for internal audit and SOX compliance teams.",
        "sector": "Enterprise SaaS",
    },
    "foodmarble": {
        "short_description": "Connected breath-testing devices for gut microbiome health",
        "description": "Digital digestive health startup making connected breath-testing devices that measure hydrogen and methane gases to track real-time gut microbiome fermentation.",
        "sector": "Bio & Health",
    },
    "autoinference": {
        "short_description": "Autonomous AI inference optimization software",
        "description": "Toronto-based Vector Institute spin-out building software that continuously automates and optimizes enterprise AI inference workloads across models and hardware.",
        "sector": "AI Infrastructure",
    },
    "verra-space": {
        "short_description": "Physics-trained AI for orbital space awareness",
        "description": "UCL spinout developing physics-trained AI models that deduce the shape, materials, and orientation of satellites and orbital objects from optical and radar signals.",
        "sector": "Defense & Space",
    },
    "riverlane": {
        "short_description": "Real-time quantum error correction hardware & software stack",
        "description": "Cambridge-based quantum computing company developing the Deltaflow real-time quantum error correction hardware and software stack across major qubit architectures.",
        "sector": "AI Infrastructure",
    },
    "simplexity-robotics": {
        "short_description": "Humanoid robotics and embodied physical AI world models",
        "description": "Suzhou-based physical AI startup developing embodied world models and wheeled humanoid robots such as iX for industrial and commercial service tasks.",
        "sector": "Robotics & Physical AI",
    },
    "allinkbio": {
        "short_description": "Clinical-stage antibody-drug conjugates for oncology",
        "description": "Shanghai-based clinical-stage biotech developing FGFR2b and bispecific EGFR/c-MET antibody-drug conjugates and conditionally active immuno-oncology therapies.",
        "sector": "Bio & Health",
    },
    "altair": {
        "short_description": "Ultra-low-power cellular modems for personal AI wearables",
        "description": "Israel-based semiconductor company building the ultra-low-power ALT1550 quad-mode cellular modem chipset for standalone personal AI wearables and edge IoT devices.",
        "sector": "AI Infrastructure",
    },
    "finnable": {
        "short_description": "Digital lending platform for gold and consumer credit",
        "description": "Bengaluru-based digital lending fintech providing gold loans alongside personal, small-business, and agricultural credit across India.",
        "sector": "Fintech",
    },
    "online-estate-planner-safewill": {
        "short_description": "Digital estate planning and online will-writing platform",
        "description": "Sydney-based digital estate planning platform providing online will-writing and estate administration directly to consumers and through superannuation and financial institutions.",
        "sector": "Fintech",
    },
    "safewill": {
        "short_description": "Digital estate planning and online will-writing platform",
        "description": "Sydney-based digital estate planning platform providing online will-writing and estate administration directly to consumers and through superannuation and financial institutions.",
        "sector": "Fintech",
    },
    "zipher": {
        "short_description": "Autonomous AI agents optimizing Spark & Databricks pipelines",
        "description": "New York and Tel Aviv-based startup building autonomous AI agents that tune and optimize enterprise cloud data pipelines like Spark and Databricks for cost and SLAs.",
        "sector": "AI Infrastructure",
    },
    "aidenai": {
        "short_description": "Enterprise AI integration and legacy system modernization",
        "description": "Enterprise AI company providing an AI Builder integration layer and legacy-modernization platform to connect AI models with corporate systems in production.",
        "sector": "Enterprise SaaS",
    },
    "agon": {
        "short_description": "Synthetic simulation arena for autonomous defence systems",
        "description": "European defence AI startup building physical foundation models and a synthetic battle-arena simulation engine to train and validate autonomous military systems.",
        "sector": "Defense & Space",
    },
    "orakl-oncology": {
        "short_description": "AI-powered patient tumor organoids simulating cancer trials",
        "description": "Paris-based TechBio startup combining lab-grown 3D patient tumor organoids with clinical and multi-omic data to predict cancer drug responses and trial outcomes.",
        "sector": "Bio & Health",
    },
    "science": {
        "short_description": "Wireless retinal brain-computer interfaces restoring vision",
        "description": "Neural engineering company commercializing the PRIMA wireless subretinal implant to restore form vision in blind patients while advancing bio-hybrid brain-computer interfaces.",
        "sector": "Bio & Health",
    },
    "boba-bhai": {
        "short_description": "Omnichannel bubble tea and Korean street food QSR chain",
        "description": "Indian quick-service restaurant chain operating omnichannel bubble tea and Korean street food outlets alongside new consumer food concepts across India.",
        "sector": "Commerce & Logistics",
    },
    "nodal-networks": {
        "short_description": "AI decision intelligence for port and rail container terminals",
        "description": "Los Angeles-based startup building the Malcom AI decision-intelligence platform to optimize container placement, equipment allocation, and throughput across port and rail terminals.",
        "sector": "Commerce & Logistics",
    },
    # Extra polish on high-visibility flagship companies
    "baseten": {
        "short_description": "High-performance inference infrastructure for custom AI models",
    },
    "cognition": {
        "short_description": "Applied AI lab behind Devin autonomous software engineer",
        "sector": "Developer Tools",
    },
    "sierra": {
        "short_description": "Conversational AI agents for enterprise customer experience",
    },
    "embo": {
        "short_description": "Physical-AI foundation models for general-purpose robotics",
    },
    "marlowe": {
        "short_description": "AI cloud infrastructure and inference optimization stack",
    },
    "commit-biologics": {
        "short_description": "Complement-activating bispecific antibodies for cancer & autoimmunity",
    },
    "uforce": {
        "short_description": "Autonomous uncrewed defense systems across sea, land & air",
    },
    "genesis-ai": {
        "short_description": "Vertically integrated physical AI foundation models & robotics",
    },
    "nuvacore": {
        "short_description": "High-efficiency server CPUs for AI data centers",
    },
    "corma": {
        "short_description": "Cybersecurity AI lab training frontier defense models",
    },
    "boltz": {
        "short_description": "AI drug discovery built on biomolecular foundation models",
    },
    "fractile": {
        "short_description": "In-memory AI inference chips for ultra-fast LLM serving",
    },
    "majestic-labs": {
        "short_description": "High-capacity memory servers for frontier AI clusters",
    },
    "covenant": {
        "short_description": "Long-range heavy-payload cruise missiles using commercial tech",
    },
    "aikido": {
        "short_description": "Developer-first code, cloud, and runtime security platform",
        "description": "Aikido Security is a developer-first application and cloud security platform that consolidates code scanning, cloud posture, and runtime protection without alert noise.",
        "sector": "Cybersecurity",
    },
    "shield-ai": {
        "short_description": "Hivemind AI pilot for autonomous defense aircraft & drones",
    },
    "zipline": {
        "short_description": "Autonomous electric drone delivery & logistics network",
    },
    "cesiumastro": {
        "short_description": "Phased-array space and airborne communications payloads",
    },
    "aries-global": {
        "short_description": "AI-native buyout platform modernizing legacy software firms",
    },
    "flapping-airplanes": {
        "short_description": "Frontier AI research lab building bio-inspired learning models",
    },
    "typesafe-ai": {
        "short_description": "Formally verifiable frontier AI models for critical code",
    },
    "langchain": {
        "short_description": "AI agent engineering framework and LangSmith observability",
    },
    "onodrim-industries": {
        "short_description": "European defense industrial scale-up modernizing manufacturing",
    },
    "agile-robots": {
        "short_description": "Physical AI and intelligent industrial robotic arms",
    },
    "rival-security": {
        "short_description": "Pay-per-success agentic AI platform fixing cloud vulnerabilities",
    },
}


def backfill(db_path: Path) -> None:
    import json
    micro_path = Path(__file__).resolve().parent / "micro_descriptions.json"
    micro_map = json.loads(micro_path.read_text(encoding="utf-8")) if micro_path.exists() else {}

    conn = vs.connect(db_path)
    try:
        rows = conn.execute("SELECT slug, name, description, short_description, sector FROM companies").fetchall()
        updated_micro = 0
        updated_distilled = 0
        still_empty = []

        for r in rows:
            slug = r["slug"]
            name = r["name"]
            desc = r["description"] or ""
            sector = r["sector"] or "AI & Software"
            cur = VERIFIED_UPDATES.get(slug)
            new_desc = (cur.get("description") if cur else None) or desc
            new_sector = (cur.get("sector") if cur else None) or sector

            if slug in micro_map and micro_map[slug]:
                new_short = vs.clean_short_description(micro_map[slug], max_len=44)
                updated_micro += 1
            elif cur and cur.get("short_description"):
                new_short = vs.clean_short_description(cur["short_description"], max_len=44)
                updated_micro += 1
            else:
                new_short = vs.distill_short_description(name, new_desc)
                if not new_short and new_desc:
                    new_short = vs.clean_short_description(new_desc, max_len=44)
                updated_distilled += 1

            conn.execute(
                "UPDATE companies SET description = ?, short_description = ?, sector = ? WHERE slug = ?",
                (new_desc, new_short, new_sector, slug),
            )
            if not new_short:
                still_empty.append((slug, name, desc))

        conn.commit()
        max_len = conn.execute("SELECT MAX(length(short_description)) FROM companies").fetchone()[0]
        print(f"Backfilled {db_path}: {updated_micro} curated micro + {updated_distilled} distilled = {updated_micro + updated_distilled} total (max_len={max_len})")
        if still_empty:
            print(f"WARNING: {len(still_empty)} still empty:", still_empty[:10])
        else:
            print("ZERO empty short_descriptions!")
    finally:
        conn.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--db", default=str(vs.DB_PATH))
    args = p.parse_args()
    backfill(Path(args.db))
