from setuptools import setup, find_packages

setup(
    name="peel",
    version="0.1.0",
    packages=find_packages(),
    entry_points={
        "console_scripts": [
            "peel=peel.cli:main",
        ],
    },
    install_requires=[],
    author="Your Name",
    description="Minimal utility manager for Arch and MangoWM",
)
