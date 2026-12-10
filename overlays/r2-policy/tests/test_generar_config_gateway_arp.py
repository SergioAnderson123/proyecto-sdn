import json
import os
import sys
import tempfile
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))

import capa3 as l3  # noqa: E402
import generar_config_gateway_arp as g  # noqa: E402
import generar_config_dhcp as gd  # noqa: E402
from plan_arboles import NOMBRES  # noqa: E402

PLAN = os.path.join(os.path.dirname(AQUI), "planes", "vnrt_topologia14.json")
PLAN_PRUEBA = os.path.join(os.path.dirname(AQUI), "planes", "prueba_aislada_capa3.json")


class TestConfigGatewayArp(unittest.TestCase):
    def setUp(self):
        with open(PLAN, encoding="utf-8") as f:
            self.plan = l3.cargar_plan(json.load(f), nombres=NOMBRES)

    def test_una_entrada_por_subred_con_deviceid(self):
        c = g.construir(self.plan)["gatewayarp"]
        self.assertEqual(len(c["gateways"]), len(self.plan.subredes))
        for e in c["gateways"]:
            self.assertTrue(e["device"].startswith("of:"))
            self.assertTrue(e["ip"].endswith(".254"))
            self.assertTrue(e["ports"])

    def test_campos_que_lee_la_app(self):
        c = g.construir(self.plan, copiar_arp=True)["gatewayarp"]
        self.assertEqual(c["gwMac"], self.plan.gw_mac)
        self.assertEqual((c["tabla"], c["prioridad"], c["copiarArp"]), (60, l3.PRIO_ARP_GATEWAY, True))

    def test_json_serializable(self):
        json.dumps(g.construir(self.plan))



class TestPlanDePrueba(unittest.TestCase):
    def test_los_gateways_de_prueba_llevan_su_propia_mac(self):
        with open(PLAN, encoding="utf-8") as f:
            plan = l3.cargar_plan(json.load(f), nombres=NOMBRES)
        with open(os.path.join(os.path.dirname(AQUI), "planes", "prueba_aislada_capa3.json"), encoding="utf-8") as f:
            prueba = l3.cargar_plan(json.load(f), nombres=NOMBRES)
        c = g.construir(plan, plan_prueba=prueba)["gatewayarp"]
        self.assertEqual(len(c["gateways"]), len(plan.subredes) + len(prueba.subredes))
        propios = [e for e in c["gateways"] if "gwMac" in e]
        self.assertEqual(len(propios), len(prueba.subredes))
        self.assertTrue(all(e["ip"].startswith("10.99.") and e["gwMac"] == prueba.gw_mac for e in propios))
        self.assertTrue(all("gwMac" not in e for e in c["gateways"] if not e["ip"].startswith("10.99.")))
        self.assertNotEqual(prueba.gw_mac, plan.gw_mac)



class TestConDhcp(unittest.TestCase):
    def test_el_servidor_dhcp_de_cada_subred_contesta_arp_con_su_mac(self):
        import generar_config_dhcp as gd
        with open(PLAN, encoding="utf-8") as f:
            plan = l3.cargar_plan(json.load(f), nombres=NOMBRES)
        dhcp = gd.construir(plan)
        c = g.construir(plan, dhcp=dhcp)["gatewayarp"]
        extra = [e for e in c["gateways"] if e["ip"].endswith(".250")]
        self.assertEqual(sorted(e["ip"] for e in extra), ["10.0.1.250", "10.0.2.250"])
        self.assertTrue(all(e["gwMac"] == dhcp["campusdhcp"]["servidorMac"] for e in extra))
        self.assertEqual(len(c["gateways"]), len(plan.subredes) + 2)


class TestLineaDeComandos(unittest.TestCase):
    def test_escribe_el_archivo_con_plan_prueba_y_dhcp(self):
        carpeta = tempfile.mkdtemp()
        dhcp_json = os.path.join(carpeta, "dhcp.json")
        with open(PLAN, encoding="utf-8") as f:
            plan = l3.cargar_plan(json.load(f), nombres=NOMBRES)
        with open(PLAN_PRUEBA, encoding="utf-8") as f:
            prueba = l3.cargar_plan(json.load(f), nombres=NOMBRES)
        with open(dhcp_json, "w", encoding="utf-8") as f:
            json.dump(gd.construir(plan), f)
        salida = os.path.join(carpeta, "g.json")
        self.assertEqual(g.main(["--plan", PLAN, "--plan-prueba", PLAN_PRUEBA, "--dhcp", dhcp_json, "--copiar-arp", "--salida", salida]), 0)
        with open(salida, encoding="utf-8") as f:
            c = json.load(f)["gatewayarp"]
        self.assertTrue(c["copiarArp"])
        self.assertEqual(len(c["gateways"]), len(plan.subredes) + 2 + len(prueba.subredes))   # subredes + servidores DHCP + plan de prueba

    def test_imprime_sin_salida(self):
        self.assertEqual(g.main(["--plan", PLAN]), 0)

    def test_detiene_si_el_plan_no_existe_o_esta_roto(self):
        self.assertEqual(g.main(["--plan", "/no/existe.json"]), 2)
        roto = os.path.join(tempfile.mkdtemp(), "roto.json")
        with open(roto, "w", encoding="utf-8") as f:
            f.write("{no es json")
        self.assertEqual(g.main(["--plan", roto]), 2)

    def test_detiene_si_el_plan_prueba_o_el_dhcp_no_existen(self):
        self.assertEqual(g.main(["--plan", PLAN, "--plan-prueba", "/no/existe.json"]), 2)
        self.assertEqual(g.main(["--plan", PLAN, "--dhcp", "/no/existe.json"]), 2)

    def test_detiene_si_una_subred_usa_un_switch_que_onos_no_conoce(self):
        carpeta = tempfile.mkdtemp()
        plan_malo = os.path.join(carpeta, "plan.json")
        with open(plan_malo, "w", encoding="utf-8") as f:
            json.dump({"gw_mac": "02:00:5E:00:00:FE",
                       "subredes": [{"nombre": "fantasma", "dispositivo": "switch-fantasma", "prefijo": "10.0.9.0/24", "gateway": "10.0.9.254", "puertos": [1]}]}, f)
        self.assertEqual(g.main(["--plan", plan_malo]), 2)


if __name__ == "__main__":
    unittest.main()
