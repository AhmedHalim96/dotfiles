from setuptools import find_packages, setup

setup(
    name="peel",
    version="0.2.0",
    packages=find_packages(
        include=[
            "peel",
            "peel.*",
            "peelgen",
            "peelgen.*",
            "peelui",
            "peelui.*",
            "peellauncher",
            "peellauncher.*",
        ]
    ),
    py_modules=["gen_config", "wallpaper", "peel_settings", "peel_launcher"],
    package_data={
        "peelgen": ["floorp-page-theme/*"],
        "peel.bootstrap": ["data/*.json"],
        "peelui": ["assets/hicolor/*/apps/*.png"],
    },
    entry_points={
        "console_scripts": [
            "peel=peel.cli:main",
        ],
    },
    install_requires=[],
    description="Peel Settings desktop control center and CLI command modules",
)
