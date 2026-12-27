import subprocess
import sys
import unittest
from pathlib import Path

SKILL = Path(__file__).parents[1] / ".claude/skills/dj"
sys.path.insert(0, str(SKILL))

import revisar_orden as dj  # noqa: E402


def check(text, total, removed=()):
    return dj.check(dj.parse(text), total, removed)


class Orden(unittest.TestCase):
    def test_orden_limpio(self):
        text = "2|A|5|90|reggaeton\n1|B|6|94|reggaeton\n3|C|7|96|reggaeton"
        self.assertEqual(check(text, 3), ([], []))

    def test_faltan_sobran_y_repetidos(self):
        errors, _ = check("1|A|5||\n1|B|5||\n9|C|5||", 3, [3])
        self.assertEqual(errors, ["Faltan: 2", "Sobran: 9", "Repetidos: 1"])

    def test_artista_seguido_cuenta_invitados_y_tildes(self):
        errors, _ = check("1|Karol G, Féid|5||\n2|FEID|5||", 2)
        self.assertEqual(errors, ["Puesto 2: feid suena dos veces seguidas"])

    def test_artista_cerca_es_aviso(self):
        errors, notes = check("1|A|5||\n2|B|5||\n3|A|5||\n4|C|5||\n5|D|5||\n6|E|5||\n7|A|5||", 7)
        self.assertEqual(errors, [])
        self.assertEqual(notes, ["Puesto 3: a vuelve con solo 1 de por medio"])

    def test_tempo_doble_es_el_mismo_pulso(self):
        self.assertEqual(check("1|A|5|94|\n2|B|5|188|\n3|C|5|92|", 3), ([], []))
        self.assertEqual(check("1|A|5|94|\n2|B|5|130|", 2)[1], ["Puesto 2: el tempo salta de 94 a 130"])

    def test_energia_picos_y_genero_suelto(self):
        text = "1|A|5||x\n2|B|9||x\n3|C|9||y\n4|D|10||x\n5|E|9||x"
        _, notes = check(text, 5)
        self.assertEqual(notes, ["Puesto 2: la energía salta de 5 a 9", "Puesto 3: y suelta en medio de x",
                                 "Puesto 5: más de 3 cumbres seguidas; falta un respiro"])

    def test_linea_mal_escrita_se_explica(self):
        for text in ("1|A|5", "x|A|5||", "1|A|11||", "1|A|5|900|"):
            with self.assertRaisesRegex(ValueError, "línea 1"):
                dj.parse(text)

    def test_por_terminal(self):
        run = lambda text: subprocess.run([sys.executable, str(SKILL / "revisar_orden.py"), "--total", "2"],
                                          input=text, capture_output=True, encoding="utf-8",
                                          env={"PYTHONIOENCODING": "utf-8", "PATH": ""})
        good = run("2|A|1||\n1|B|3||")
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertIn("numbers=2,1", good.stdout)
        self.assertEqual(run("2|A|1||").returncode, 1)
        self.assertEqual(run("basura").returncode, 1)


if __name__ == "__main__":
    unittest.main()
