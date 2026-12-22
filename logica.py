import calendar, hashlib, hmac, json, math, os, re, sqlite3, time
from xml.sax.saxutils import escape
from datetime import date, datetime
from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.charts.piecharts import Pie
from reportlab.graphics.shapes import Drawing, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle

# ===== PLANTILLAS =====
PLANTILLAS = {n: {"icono": i, "columnas": c.split("|")} for n, i, c in (
    ("Empresa", "🏢", "SKU|Nombre|Descripción|Categoría|Costo Unitario|Cantidad|Stock Mínimo|Proveedor|Reordenar"),
    ("Restaurante", "🍽️", "Nombre|Categoría|Tamaño/Medida|Costo Unitario|Uso Semanal|Cantidad|Stock Mínimo|Vencimiento|Proveedor"),
    ("Oficina", "📎", "N° Único|Nombre|Proveedor|Costo Unitario|Cantidad|Stock Mínimo|Fecha Último Pedido"),
    ("Equipos/Herramientas", "🔧", "N° Artículo|Nombre|Descripción|Tipo|Ubicación|Condición|Proveedor|Años Servicio Rest.|Valor Inicial|Pago Mensual|Cantidad"),
    ("TI", "💻", "Nombre|Versión|Proveedor|Tipo (HW/SW)|Licencias|Vencimiento Licencia|Ubicación|Cantidad|Costo Unitario"),
    ("Ropa", "👕", "N° Artículo|Nombre|Talla|Ubicación|Costo Unitario|Cantidad|Stock Mínimo|Descontinuado|Proveedor"),
    ("Químicos", "🧪", "Nombre Sustancia|Concentración|N° CAS|Clase Peligro|Cantidad|Unidad|Ubicación|Proveedor|Stock Mínimo"),
    ("Hogar", "🏠", "Área|Descripción|Origen|Costo|Garantía|Fecha Compra|Fabricante|N° Serie|Fotografía/Enlace"),
    ("Médico", "🩺", "Medicamento/Equipo|Dosis|Frecuencia|Afección Tratada|Receta Médico|Notas|Cantidad|Stock Mínimo|Vencimiento"),
    ("Vehículos", "🚗", "Nombre Artículo|Fabricante|Cantidad|Costo Unitario|Días para Reorden|Cantidad Reorden|Ubicación"),
    ("Comestibles", "🛒", "Nombre|Categoría|Tamaño|Costo Unitario|Cantidad|Vencimiento|Cronograma Reorden|Valor Total"))}


# ===== PAÍSES: moneda, impuesto, tasa general %, ID fiscal, coma decimal =====
PAISES = {n: {"pais": n, "moneda": m, "impuesto": i, "tasa": t, "id": d, "coma": c, "numero": ""}
          for n, m, i, t, d, c in (
    ("República Dominicana", "RD$", "ITBIS", "18", "RNC", False), ("México", "MX$", "IVA", "16", "RFC", False),
    ("Colombia", "COP ", "IVA", "19", "NIT", True), ("Perú", "S/ ", "IGV", "18", "RUC", False),
    ("Chile", "CLP ", "IVA", "19", "RUT", True), ("Argentina", "ARS ", "IVA", "21", "CUIT", True),
    ("Ecuador", "US$", "IVA", "15", "RUC", False), ("Panamá", "B/. ", "ITBMS", "7", "RUC", False),
    ("Costa Rica", "CRC ", "IVA", "13", "Cédula jurídica", True), ("Guatemala", "Q ", "IVA", "12", "NIT", False),
    ("Honduras", "L ", "ISV", "15", "RTN", False), ("El Salvador", "US$", "IVA", "13", "NIT", False),
    ("Nicaragua", "C$", "IVA", "15", "RUC", False), ("Venezuela", "Bs ", "IVA", "16", "RIF", True),
    ("Bolivia", "Bs ", "IVA", "13", "NIT", True), ("Paraguay", "PYG ", "IVA", "10", "RUC", True),
    ("Uruguay", "UYU ", "IVA", "22", "RUT", True), ("España", "€", "IVA", "21", "NIF", True),
    ("Estados Unidos", "US$", "Sales Tax", "0", "EIN", False), ("Otro", "$", "Impuesto", "0", "ID fiscal", False))}


# ===== BASE DE DATOS =====
class Database:
    def __init__(self, db_name="inventario.db"):
        self.conn = sqlite3.connect(db_name, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS config (id INTEGER PRIMARY KEY CHECK (id = 1), tipo_inventario TEXT, tema TEXT DEFAULT 'claro');
        CREATE TABLE IF NOT EXISTS usuarios (id INTEGER PRIMARY KEY AUTOINCREMENT, usuario TEXT UNIQUE NOT NULL,
            clave TEXT NOT NULL, nombre_completo TEXT, rol TEXT DEFAULT 'Operador', activo INTEGER DEFAULT 1);
        CREATE TABLE IF NOT EXISTS articulos (id INTEGER PRIMARY KEY AUTOINCREMENT, tipo_inventario TEXT, datos_json TEXT);
        CREATE TABLE IF NOT EXISTS movimientos (id INTEGER PRIMARY KEY AUTOINCREMENT, articulo_id INTEGER,
            fecha_registro TEXT, usuario_asignado TEXT, area_destino TEXT, ubicacion_actual TEXT, estado_asignacion TEXT);
        CREATE TABLE IF NOT EXISTS calendario_eventos (id INTEGER PRIMARY KEY AUTOINCREMENT, titulo TEXT,
            tipo_evento TEXT, fecha TEXT, articulo_id INTEGER, completado INTEGER DEFAULT 0);
        """)
        if "tema" not in [r["name"] for r in self.consultar("PRAGMA table_info(config)")]:
            self.ejecutar("ALTER TABLE config ADD COLUMN tema TEXT DEFAULT 'claro'")

    def ejecutar(self, q, p=()):
        cur = self.conn.execute(q, p)
        self.conn.commit()
        return cur

    def consultar(self, q, p=()):
        return [dict(r) for r in self.conn.execute(q, p).fetchall()]

    def tipo_actual(self):
        r = self.consultar("SELECT tipo_inventario FROM config WHERE id=1")
        return r[0]["tipo_inventario"] if r else None

    def get_tema(self):
        r = self.consultar("SELECT tema FROM config WHERE id=1")
        return (r[0]["tema"] if r else None) or "claro"

    def set_tema(self, tema):
        self.ejecutar("UPDATE config SET tema=? WHERE id=1", (tema,))

    def articulos_actuales(self):
        filas = self.consultar("SELECT id, datos_json FROM articulos WHERE tipo_inventario=?", (self.tipo_actual(),))
        return [{"id": r["id"], **json.loads(r["datos_json"])} for r in filas]


# ===== core =====

PERMISOS = {"Administrador": {"articulos", "categorias", "movimientos", "calendario", "reportes", "usuarios", "respaldo"},
            "Supervisor": {"articulos", "categorias", "movimientos", "calendario", "reportes"},
            "Operador": {"movimientos", "calendario"}}
TIPOS_MOV = {"Entrada": 1, "Devolución": 1, "Retorno": 1, "Salida": -1,
             "Asignación": -1, "Transferencia": 0, "Ajuste": None}
NUMERICOS = ("Costo Unitario", "Costo", "Valor Inicial", "Cantidad", "Stock Mínimo", "Impuesto %")


def hashear(clave, sal=None):
    sal = sal or os.urandom(16)
    h = hashlib.pbkdf2_hmac("sha256", clave.encode(), sal, 200_000)
    return f"pbkdf2${sal.hex()}${h.hex()}"


def numero(v):
    try:
        n = float(v)
    except (TypeError, ValueError):
        return 0.0
    return n if math.isfinite(n) else 0.0


class Negocio(Database):
    def __init__(self):
        super().__init__()
        self.usuario = None
        self.ejecutar("CREATE TABLE IF NOT EXISTS pais (id INTEGER PRIMARY KEY, datos TEXT)")
        for tabla, col in (("usuarios", "intentos INTEGER DEFAULT 0"), ("usuarios", "bloqueado REAL DEFAULT 0"),
                           ("movimientos", "tipo TEXT"), ("movimientos", "cantidad REAL"),
                           ("movimientos", "motivo TEXT")):
            if col.split()[0] not in [r["name"] for r in self.consultar(f"PRAGMA table_info({tabla})")]:
                self.ejecutar(f"ALTER TABLE {tabla} ADD COLUMN {col}")
        self.ejecutar("CREATE TABLE IF NOT EXISTS categorias (tipo TEXT, nombre TEXT, UNIQUE(tipo, nombre))")
        self.ejecutar("CREATE TABLE IF NOT EXISTS auditoria (fecha TEXT, usuario TEXT, accion TEXT)")
        for u in self.consultar("SELECT id, clave FROM usuarios"):
            if not u["clave"].startswith("pbkdf2$"):
                insegura = u["clave"] == "1234"  # claves por defecto: cuenta desactivada
                self.ejecutar("UPDATE usuarios SET clave=?, activo=CASE WHEN ? THEN 0 ELSE activo END WHERE id=?",
                              (hashear(os.urandom(12).hex() if insegura else u["clave"]), insegura, u["id"]))

    def requiere(self, permiso):
        if not self.usuario or permiso not in PERMISOS.get(self.usuario["rol"], set()):
            raise PermissionError("No tienes permiso para esta operación")

    def auditar(self, accion):
        self.ejecutar("INSERT INTO auditoria VALUES (?,?,?)",
                      (datetime.now().isoformat(" ", "seconds"), self.usuario["usuario"], accion))

    # ---------- autenticación
    def hay_admin(self):
        return bool(self.consultar("SELECT 1 FROM usuarios WHERE rol='Administrador' AND activo=1"))

    def guardar_usuario(self, usuario, clave, nombre, rol, inicial=False):
        if not (inicial and not self.hay_admin()):
            self.requiere("usuarios")
        if not usuario.strip() or len(clave) < 8 or rol not in PERMISOS:
            raise ValueError("Usuario obligatorio y contraseña de 8 caracteres o más")
        if self.usuario and usuario.strip() == self.usuario["usuario"] and rol != self.usuario["rol"]:
            raise ValueError("No puedes cambiar tu propio rol")
        self.ejecutar("""INSERT INTO usuarios (usuario, clave, nombre_completo, rol) VALUES (?,?,?,?)
            ON CONFLICT(usuario) DO UPDATE SET clave=excluded.clave, nombre_completo=excluded.nombre_completo,
            rol=excluded.rol, activo=1, intentos=0, bloqueado=0""", (usuario.strip(), hashear(clave), nombre, rol))

    # ---------- país
    def pais(self):
        r = self.consultar("SELECT datos FROM pais WHERE id=1")
        return json.loads(r[0]["datos"]) if r else dict(PAISES["República Dominicana"])

    def guardar_pais(self, datos):
        self.requiere("respaldo")  # solo administrador
        if not 0 <= numero(datos["tasa"]) <= 100 or datos["tasa"].strip() == "":
            raise ValueError("La tasa debe estar entre 0 y 100")
        self.ejecutar("INSERT OR REPLACE INTO pais VALUES (1,?)", (json.dumps(datos, ensure_ascii=False),))
        self.auditar(f"País configurado: {datos['pais']}")

    def dinero(self, v):
        p = self.pais()
        t = f"{v:,.2f}"
        if p["coma"]:
            t = t.translate(str.maketrans(",.", ".,"))
        return p["moneda"] + t

    def impuesto(self, a):
        tasa = a.get("Impuesto %")
        return self.valor(a) * numero(self.pais()["tasa"] if tasa in (None, "") else tasa) / 100

    def fecha(self, iso):
        try:
            d = datetime.fromisoformat(iso)
        except ValueError:
            return iso
        return d.strftime("%m/%d/%Y" if self.pais()["pais"] == "Estados Unidos" else "%d/%m/%Y")

    def registrar(self, usuario, clave, nombre):
        usuario = usuario.strip()
        if not re.fullmatch(r"[A-Za-z0-9._-]{3,30}", usuario) or len(clave) < 8:
            raise ValueError("Usuario de 3 a 30 letras o números y contraseña de 8 caracteres o más")
        if self.consultar("SELECT COUNT(*) AS n FROM usuarios WHERE activo=0")[0]["n"] >= 20:
            raise ValueError("Hay demasiadas cuentas pendientes. Avisa al administrador")
        if self.consultar("SELECT 1 FROM usuarios WHERE usuario=?", (usuario,)):
            raise ValueError("Ese usuario ya existe")
        self.ejecutar("INSERT INTO usuarios (usuario, clave, nombre_completo, rol, activo) VALUES (?,?,?,'Operador',0)",
                      (usuario, hashear(clave), nombre))

    def login(self, usuario, clave):
        r = self.consultar("SELECT * FROM usuarios WHERE usuario=?", (usuario.strip(),))
        u = r[0] if r else None
        if u and u["bloqueado"] > time.time():
            raise ValueError("No se pudo entrar. Revisa los datos o intenta en unos minutos")
        ok = bool(u and u["activo"]) and hmac.compare_digest(
            hashear(clave, bytes.fromhex(u["clave"].split("$")[1])), u["clave"])
        if not ok:
            if u:
                n = u["intentos"] + 1
                self.ejecutar("UPDATE usuarios SET intentos=?, bloqueado=? WHERE id=?",
                              (n % 5, time.time() + 300 if n >= 5 else 0, u["id"]))
            raise ValueError("No se pudo entrar. Revisa los datos o intenta en unos minutos")
        self.ejecutar("UPDATE usuarios SET intentos=0 WHERE id=?", (u["id"],))
        self.usuario = u
        self.auditar("Inicio de sesión")

    def cambiar_clave(self, actual, nueva):
        sal = bytes.fromhex(self.usuario["clave"].split("$")[1])
        if not hmac.compare_digest(hashear(actual, sal), self.usuario["clave"]):
            raise ValueError("La contraseña actual no es correcta")
        if len(nueva) < 8:
            raise ValueError("Mínimo 8 caracteres")
        self.ejecutar("UPDATE usuarios SET clave=? WHERE id=?", (hashear(nueva), self.usuario["id"]))
        self.usuario = self.consultar("SELECT * FROM usuarios WHERE id=?", (self.usuario["id"],))[0]

    # ---------- artículos y categorías
    def activar(self, uid, activo):
        self.requiere("usuarios")
        if uid == self.usuario["id"]:
            raise ValueError("No puedes desactivar tu propia cuenta")
        self.ejecutar("UPDATE usuarios SET activo=?, intentos=0, bloqueado=0 WHERE id=?", (int(activo), uid))
        self.auditar(f"Cuenta #{uid} {'activada' if activo else 'desactivada'}")

    def set_tipo(self, tipo):
        self.requiere("respaldo")
        self.ejecutar("INSERT OR REPLACE INTO config (id, tipo_inventario, tema) VALUES (1,?,?)",
                      (tipo, self.get_tema()))

    def columnas(self):
        base = PLANTILLAS[self.tipo_actual()]["columnas"]
        return base + [c for c in ("Categoría", "Cantidad", "Stock Mínimo", "Impuesto %") if c not in base]

    @staticmethod
    def nombre(a):
        for c in ("Nombre", "Descripción", "Nombre Artículo", "Medicamento/Equipo", "Nombre Sustancia"):
            if a.get(c):
                return str(a[c])
        return f"#{a.get('id')}"

    @staticmethod
    def valor(a):
        costo = a.get("Costo Unitario") or a.get("Costo") or a.get("Valor Inicial")
        cant = a.get("Cantidad")
        return numero(costo) * (1 if cant in (None, "") else numero(cant))

    def bajos(self):
        return [a for a in self.articulos_actuales()
                if numero(a.get("Stock Mínimo")) and numero(a.get("Cantidad")) <= numero(a.get("Stock Mínimo"))]

    def guardar_articulo(self, datos, art_id=None):
        self.requiere("articulos")
        if not any(datos.get(c, "").strip() for c in self.columnas()[:2]):
            raise ValueError("Completa el nombre o código del artículo")
        for c in NUMERICOS:
            v = datos.get(c, "")
            if v and (numero(v) < 0 or (numero(v) == 0 and v.strip("0. "))):
                raise ValueError(f"{c} debe ser un número no negativo")
        if art_id:
            old = next(a for a in self.articulos_actuales() if a["id"] == art_id)
            datos["Cantidad"] = old.get("Cantidad", "")  # solo cambia por movimientos
            self.ejecutar("UPDATE articulos SET datos_json=? WHERE id=?",
                          (json.dumps(datos, ensure_ascii=False), art_id))
        else:
            self.ejecutar("INSERT INTO articulos (tipo_inventario, datos_json) VALUES (?,?)",
                          (self.tipo_actual(), json.dumps(datos, ensure_ascii=False)))
        self.auditar(f"Artículo guardado: {self.nombre(datos)}")

    def eliminar_articulo(self, art_id):
        self.requiere("articulos")
        self.ejecutar("DELETE FROM articulos WHERE id=?", (art_id,))  # el historial se conserva
        self.auditar(f"Artículo #{art_id} eliminado")

    def categorias(self):
        nombres = {r["nombre"] for r in self.consultar(
            "SELECT nombre FROM categorias WHERE tipo=?", (self.tipo_actual(),))}
        usadas = [a.get("Categoría") for a in self.articulos_actuales() if a.get("Categoría")]
        return [(n, usadas.count(n)) for n in sorted(nombres | set(usadas))]

    def categoria(self, nueva, anterior=None):
        """Crea, renombra (anterior) o elimina (nueva=None) una categoría."""
        self.requiere("categorias")
        tipo = self.tipo_actual()
        arts = [a for a in self.articulos_actuales() if a.get("Categoría") == anterior and anterior]
        if nueva is None and arts:
            raise ValueError("Tiene artículos asociados")
        if nueva is not None and (not nueva.strip() or nueva.strip() in dict(self.categorias())):
            raise ValueError("Nombre vacío o repetido")
        with self.conn:
            self.conn.execute("DELETE FROM categorias WHERE tipo=? AND nombre=?", (tipo, anterior))
            if nueva:
                self.conn.execute("INSERT INTO categorias VALUES (?,?)", (tipo, nueva.strip()))
                for a in arts:
                    art_id = a.pop("id")
                    a["Categoría"] = nueva.strip()
                    self.conn.execute("UPDATE articulos SET datos_json=? WHERE id=?",
                                      (json.dumps(a, ensure_ascii=False), art_id))

    # ---------- movimientos (transaccionales)
    def mover(self, art_id, tipo, cantidad, destino, motivo):
        self.requiere("movimientos")
        n = numero(cantidad)
        if n < 0 or (n == 0 and (tipo != "Ajuste" or cantidad.strip() != "0")):
            raise ValueError("Cantidad no válida")
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            a = json.loads(self.conn.execute("SELECT datos_json FROM articulos WHERE id=?", (art_id,)).fetchone()[0])
            actual = a.get("Cantidad")
            actual = 1.0 if actual in (None, "") else numero(actual)
            signo = TIPOS_MOV[tipo]
            final = n if signo is None else actual + signo * n
            if final < 0 or (signo == 0 and n > actual):
                raise ValueError(f"Existencias insuficientes ({actual:g})")
            origen = a.get("Ubicación", "")
            if tipo == "Transferencia" and destino:
                a["Ubicación"] = destino  # traslada el artículo completo
            a["Cantidad"] = final
            self.conn.execute("UPDATE articulos SET datos_json=? WHERE id=?",
                              (json.dumps(a, ensure_ascii=False), art_id))
            self.conn.execute("""INSERT INTO movimientos (articulo_id, fecha_registro, usuario_asignado,
                area_destino, ubicacion_actual, estado_asignacion, tipo, cantidad, motivo) VALUES (?,?,?,?,?,?,?,?,?)""",
                (art_id, datetime.now().isoformat(" ", "minutes"), self.usuario["usuario"], destino,
                 destino or origen, self.nombre(a), tipo, n, motivo))

    def movimientos(self, desde="", hasta=""):
        return self.consultar("""SELECT * FROM movimientos WHERE tipo IS NOT NULL
            AND substr(fecha_registro,1,10) BETWEEN ? AND ? ORDER BY id DESC""",
            (desde or "0000-01-01", hasta or "9999-12-31"))

    def respaldar(self, ruta):
        self.requiere("respaldo")
        destino = sqlite3.connect(ruta)
        with destino:
            self.conn.backup(destino)
        destino.close()
        self.auditar("Respaldo creado")

# ===== reportes =====

PALETA = [colors.HexColor(c) for c in ("#4338CA", "#3B82F6", "#10B981", "#F59E0B", "#F97316", "#101828")]


def grafico(titulo, datos, circular=False):
    d = Drawing(460, 210)
    d.add(String(0, 195, titulo, fontName="Helvetica-Bold", fontSize=11))
    datos = sorted(datos.items(), key=lambda x: -x[1])
    if len(datos) > 6:
        datos = datos[:5] + [("Otros", sum(v for _, v in datos[5:]))]
    datos = [(str(k)[:14], v) for k, v in datos if v > 0]
    if not datos:
        d.add(String(0, 100, "Sin datos en este período", fontSize=9))
        return d
    if circular:
        g = Pie()
        g.x, g.y, g.width, g.height = 150, 15, 160, 160
        g.data = [v for _, v in datos]
        total = sum(g.data)
        g.labels = [f"{k} ({v / total:.0%})" for k, v in datos]
        g.sideLabels = True
        for i in range(len(datos)):
            g.slices[i].fillColor = PALETA[i]
    else:
        g = VerticalBarChart()
        g.x, g.y, g.width, g.height = 50, 30, 390, 145
        g.data = [[v for _, v in datos]]
        g.categoryAxis.categoryNames = [k for k, _ in datos]
        g.categoryAxis.labels.fontSize = 8
        g.valueAxis.valueMin = 0
        g.bars[0].fillColor = PALETA[0]
    d.add(g)
    return d


def tabla(filas):
    t = Table(filas, repeatRows=1, hAlign="LEFT")
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PALETA[5]), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 8), ("GRID", (0, 0), (-1, -1), .4, colors.lightgrey),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#EEF2FF")])]))
    return t


def generar_pdf(n, ruta, desde="", hasta="", categoria=""):
    """Las fechas filtran movimientos; las existencias son las actuales."""
    n.requiere("reportes")
    for f in (desde, hasta):
        if f:
            datetime.strptime(f, "%Y-%m-%d")
    arts = [a for a in n.articulos_actuales() if not categoria or a.get("Categoría") == categoria]
    ids = {a["id"] for a in arts}
    movs = [m for m in n.movimientos(desde, hasta) if not categoria or m["articulo_id"] in ids]
    cats = {}
    for a in arts:
        c = cats.setdefault(a.get("Categoría") or "Sin categoría", [0, 0.0, 0.0])
        c[0] += 1
        c[1] += numero(a.get("Cantidad"))
        c[2] += n.valor(a)
    total = sum(c[2] for c in cats.values())
    por_tipo = {}
    for m in movs:
        por_tipo[m["tipo"]] = por_tipo.get(m["tipo"], 0) + 1
    bajos = [a for a in n.bajos() if a["id"] in ids]

    s = getSampleStyleSheet()
    h = lambda t: Paragraph(escape(t), s["Heading2"])
    historia = [
        Paragraph("Informe general de inventario", s["Title"]),
        Paragraph(escape(f"{n.pais()['pais']} | {n.pais()['id']}: {n.pais()['numero'] or '-'} | Plantilla: {n.tipo_actual()} | Generado: {n.fecha(datetime.now().isoformat())}"), s["Normal"]),
        h("Resumen"),
        tabla([["Artículos", "Categorías", "Unidades", "Valor total", "Stock bajo", "Agotados"],
               [len(arts), len(cats), f"{sum(c[1] for c in cats.values()):g}", n.dinero(total), len(bajos),
                sum(1 for a in arts if a.get("Cantidad") not in (None, "") and numero(a["Cantidad"]) == 0)]]),
        h(f"{n.pais()['impuesto']} estimado sobre el valor del inventario"),
        tabla([["Valor sin impuesto", n.pais()["impuesto"], "Valor con impuesto"],
               [n.dinero(total), n.dinero(sum(map(n.impuesto, arts))),
                n.dinero(total + sum(map(n.impuesto, arts)))]]),
        h("Por categoría"),
        tabla([["Categoría", "Artículos", "Unidades", "Valor", "%"]] +
              [[k[:35], c[0], f"{c[1]:g}", n.dinero(c[2]), f"{c[2] / total:.1%}" if total else "0%"]
               for k, c in cats.items()]),
        grafico("Valor por categoría", {k: c[2] for k, c in cats.items()}),
        grafico("Distribución de unidades", {k: c[1] for k, c in cats.items()}, True),
        h("Stock bajo"),
        tabla([["Artículo", "Cantidad", "Mínimo"]] +
              [[n.nombre(a)[:50], a.get("Cantidad"), a.get("Stock Mínimo")] for a in bajos]),
        h(f"Movimientos ({desde or 'inicio'} a {hasta or 'hoy'})"),
        grafico("Operaciones por tipo", por_tipo),
        tabla([["Fecha", "Artículo", "Tipo", "Cant.", "Usuario"]] +
              [[n.fecha(m["fecha_registro"]), str(m["estado_asignacion"])[:35], m["tipo"], f"{m['cantidad']:g}",
                m["usuario_asignado"]] for m in movs]),
    ]

    def pie_pagina(c, doc):
        c.setFont("Helvetica", 8)
        c.drawRightString(560, 25, f"Página {doc.page}")

    SimpleDocTemplate(ruta, pagesize=letter).build(historia, onFirstPage=pie_pagina, onLaterPages=pie_pagina)

