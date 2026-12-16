import argparse
import json

from app.core.config import Settings, local_environment
from app.services.model_manager import download, model_info


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("download", "doctor", "init"))
    args = parser.parse_args()
    settings = Settings()
    settings.initialize()
    if args.command == "download":
        try:
            download(settings.model_path)
        except RuntimeError as exc:
            parser.exit(1, f"{exc}\n")
        print(f"模型完整性校验通过：{settings.model_path}")
    elif args.command == "doctor":
        print(json.dumps({"system": local_environment(settings.data),
                          "model": model_info(settings.model_path)}, ensure_ascii=False, indent=2))
    else:
        from app.repositories.jobs import Repository

        Repository(settings).initialize()


if __name__ == "__main__":
    main()
