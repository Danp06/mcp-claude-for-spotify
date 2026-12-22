import argparse
import sys
import time

from . import auth, config
from .errors import AppError


def main() -> None:
    parser = argparse.ArgumentParser(prog="mcp-claude-for-spotify", description="Servidor MCP para tu biblioteca de Spotify.")
    commands = parser.add_subparsers(dest="command")
    login = commands.add_parser("login", help="abre el navegador para autorizar tu cuenta")
    login.add_argument("--client-id", help="se guarda en tu carpeta de usuario")
    commands.add_parser("logout", help="borra el token guardado")
    commands.add_parser("status", help="dice si hay sesión, sin mostrar tokens")
    args = parser.parse_args()

    try:
        if args.command == "login":
            if args.client_id:
                config.save_client_id(args.client_id)
            auth.login()
            print("Sesión iniciada. El token quedó en tu carpeta de usuario.", file=sys.stderr)
        elif args.command == "logout":
            (config.config_dir() / "token.json").unlink(missing_ok=True)
            print("Token borrado.", file=sys.stderr)
        elif args.command == "status":
            data = config.read_json(config.config_dir() / "token.json")
            if not data:
                print("Sin sesión.", file=sys.stderr)
            else:
                days = 180 - int((time.time() - data.get("authorized_at", time.time())) // 86400)
                print(f"Hay sesión. Habrá que repetir el login en unos {days} días.", file=sys.stderr)
        else:
            from .server import serve
            serve()
    except (AppError, ValueError) as exc:
        sys.exit(f"Error: {exc}")


if __name__ == "__main__":
    main()
