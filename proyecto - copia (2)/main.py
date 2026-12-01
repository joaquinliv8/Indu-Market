from flask import Flask, render_template, url_for, request, redirect, session, flash
import oracledb

# >>> COMPLETAR AQUI: si su carpeta Instant Client está en otra ruta, cambiarla aquí
oracledb.init_oracle_client(lib_dir=r"C:\oracle\instantclient_19_33")

app = Flask(__name__)
app.config["SECRET_KEY"] = '4495d60fb193c77b54e891a4fe200e7e'


#FUNCION PARA CONTAR LOS ITEMS DE CARRITO
@app.context_processor
def inyectar_total_carrito():
    carrito = session.get("carrito", {})
    total_carrito = sum(int(cant) for cant in carrito.values()) if isinstance(carrito, dict) else 0
    return {"total_carrito": total_carrito}

def requiere_mantenedor(func):
    def wrapper(*args, **kwargs):
        if "usuario" in session and session.get("rol") == "MANTENEDOR":
            return func(*args, **kwargs)
        flash("Acceso restringido: solo el mantenedor puede realizar esta acción.", "danger")
        return redirect(url_for("productos"))
    wrapper.__name__ = func.__name__
    return wrapper


def requiere_comprador(func):
    def wrapper(*args, **kwargs):
        if "usuario" in session and session.get("rol") == "COMPRADOR":
            return func(*args, **kwargs)
        flash("Acceso restringido: solo el comprador puede realizar esta acción.", "danger")
        return redirect(url_for("productos"))
    wrapper.__name__ = func.__name__
    return wrapper




@app.route("/", methods=["POST", "GET"])
def inicio():
    # CAMBIO: ahora "/" muestra inicio.html en vez de redirigir a productos
    return render_template("inicio.html")

@app.route("/registrar_usuario", methods=["POST", "GET"])
def registrar_usuario():
    if request.method == "POST":
        usuario = dict()
        # CAMBIO: .get(..., "") y .strip() para validar campos obligatorios sin error si faltan datos
        usuario["rut"] = request.form.get("rut_usuario", "").strip().upper()
        usuario["nombre"] = request.form.get("nombre_usuario", "").strip()
        usuario["apellidos"] = request.form.get("apellidos_usuario", "").strip()
        usuario["contrasena"] = request.form.get("contrasena_usuario", "").strip()

        # CAMBIO: si falta algún dato obligatorio, avisa y vuelve al formulario sin llamar al SP
        if not all([usuario["rut"], usuario["nombre"], usuario["apellidos"], usuario["contrasena"]]):
            flash("Faltan llenar datos: todas las casillas son obligatorias.", "danger")
            return redirect(url_for("registrar_usuario"))

        # Todo registro desde la web queda fijo como COMPRADOR
        usuario["rol"] = "COMPRADOR"
        conexion = conectar_bdd()
        if conexion:
            sentencia = conexion.cursor()
            resultado = sentencia.var(oracledb.DB_TYPE_VARCHAR)
            mensaje = sentencia.var(oracledb.DB_TYPE_VARCHAR)
            sentencia.callproc(
                "INSERTAR_USUARIO",
                (usuario["rut"], usuario["nombre"], usuario["apellidos"], usuario["contrasena"], resultado, mensaje, usuario["rol"])
            )
            sentencia.close()
            conexion.close()
            flash(mensaje.getvalue(), "success" if resultado.getvalue() == "TRUE" else "danger")
        else:
            flash("No se pudo realizar la conexion", "danger")
        # Vuelve al formulario de registro para mostrar el mensaje flash (no a productos)
        return redirect(url_for("registrar_usuario"))
    else:
        # En GET muestra registro.html (ya no existe inicio.html)
        return render_template("registro.html")

    
@app.route("/productos", methods=["GET"])
def productos():
    rol = session.get("rol")
    conexion = conectar_bdd(rol)

    # CAMBIO: lee los filtros desde la URL (?categoria=...&orden=...)
    codigo_categoria = request.args.get("categoria", "").strip()
    orden = request.args.get("orden", "").strip().lower()

    # CAMBIO: define el ORDER BY permitido (mantiene P.CODIGO por defecto)
    if orden == "asc":
        order_by = "ORDER BY P.PRECIO ASC"
    elif orden == "desc":
        order_by = "ORDER BY P.PRECIO DESC"
    else:
        order_by = "ORDER BY P.CODIGO"

    if conexion:
        pref = "SYSTEM." if rol in ("MANTENEDOR", "COMPRADOR") else ""
        sentencia = conexion.cursor()

        # CAMBIO: consulta las categorías para llenar el <select> en productos.html
        sentencia.execute(f"SELECT CODIGO, NOMBRE FROM {pref}CATEGORIA ORDER BY CODIGO")
        categorias = [fila for fila in sentencia]

        # CAMBIO: consulta de productos con filtro opcional por categoría y orden dinámico
        sql = f"""
            SELECT P.CODIGO, P.NOMBRE, P.PRECIO, C.NOMBRE, P.STOCK, P.RUT_USUARIO
            FROM {pref}PRODUCTO P
            JOIN {pref}CATEGORIA C ON P.CODIGO_CATEGORIA = C.CODIGO
            WHERE 1=1
        """
        params = {}
        if codigo_categoria:
            sql += " AND P.CODIGO_CATEGORIA = :codigo_categoria"
            params["codigo_categoria"] = codigo_categoria

        sql += f" {order_by}"
        sentencia.execute(sql, params)
        productos = [fila for fila in sentencia]

        sentencia.close()
        conexion.close()
        return render_template(
            "productos.html",
            productos=productos,
            categorias=categorias,
            codigo_categoria=codigo_categoria,
            orden=orden,
            usuario=session.get("usuario"),
            rol=rol,
            carrito=session.get("carrito", {})
        )
    else:
        flash("No se pudo realizar la conexion", "danger")
        return render_template(
            "productos.html",
            productos=[],
            categorias=[],
            codigo_categoria=codigo_categoria,
            orden=orden,
            usuario=session.get("usuario"),
            rol=rol
        )

@app.route("/inicio_sesion", methods=["POST", "GET"])
def inicio_sesion():
    if request.method == "POST":
        usuario = dict()
        # CAMBIO: .get(..., "") y .strip() para validar campos obligatorios sin error
        usuario["rut"] = request.form.get("rut_usuario", "").strip().upper()
        usuario["contrasena"] = request.form.get("contrasena_usuario", "").strip()

        # CAMBIO: si falta RUT o contraseña, avisa y vuelve a inicio_sesion
        if not usuario["rut"] or not usuario["contrasena"]:
            flash("Faltan llenar datos: debes ingresar RUT y contraseña.", "danger")
            return redirect(url_for("inicio_sesion"))

        conexion = conectar_bdd()
        if conexion:
            sentencia = conexion.cursor()
            resultado = sentencia.var(oracledb.DB_TYPE_VARCHAR)
            mensaje = sentencia.var(oracledb.DB_TYPE_VARCHAR)
            sentencia.callproc("INICIAR_SESION", (usuario["rut"], usuario["contrasena"], resultado, mensaje))
            if resultado.getvalue() == "TRUE":
                sentencia.execute("SELECT ROL, NOMBRE FROM USUARIO WHERE RUT = :rut", {"rut": usuario["rut"]})
                fila = sentencia.fetchone()
                session["usuario"] = usuario["rut"]
                session["rol"] = fila[0] if fila else None
                session["nombre_usuario"] = fila[1] if fila else usuario["rut"]
                session["carrito"] = {}
                flash(mensaje.getvalue(), "success")
                sentencia.close()
                conexion.close()
                return redirect(url_for("productos"))
            else:
                # CAMBIO: si las credenciales fallan, vuelve a inicio_sesion mostrando el mensaje
                flash(mensaje.getvalue(), "danger")
                sentencia.close()
                conexion.close()
                return redirect(url_for("inicio_sesion"))
        else:
            flash("No se pudo realizar la conexion", "danger")
            return redirect(url_for("inicio_sesion"))
    else:
        return render_template("inicio_sesion.html")

    

@app.route("/insertar_producto", methods=["POST", "GET"])
@requiere_mantenedor
def insertar_producto():
    rol = session.get("rol")
    pref = "SYSTEM." if rol == "MANTENEDOR" else ""
    if request.method == "POST":
        productos = dict()
        # CAMBIO: .get(..., "") y .strip() para detectar casillas vacías sin KeyError ni espacios sueltos
        productos["codigo"] = request.form.get("codigo_producto", "").strip()
        productos["nombre"] = request.form.get("nombre_producto", "").strip()
        productos["precio"] = request.form.get("precio_producto", "").strip()
        productos["categoria"] = request.form.get("categoria_producto", "").strip()
        productos["stock"] = request.form.get("stock_producto", "").strip()

        # CAMBIO: si falta algún dato, avisa y vuelve a insertar_producto.html cargando categorías
        if not all([productos["codigo"], productos["nombre"], productos["precio"], productos["categoria"], productos["stock"]]):
            flash("Faltan llenar datos: todas las casillas son obligatorias.", "danger")
            conexion = conectar_bdd(rol)
            categorias = []
            if conexion:
                sentencia = conexion.cursor()
                sentencia.execute(f"SELECT * FROM {pref}CATEGORIA ORDER BY CODIGO")
                categorias = [fila for fila in sentencia]
                sentencia.close()
                conexion.close()
            return render_template("insertar_producto.html", categorias=categorias, rol=rol)

        conexion = conectar_bdd(rol)
        if conexion:
            sentencia = conexion.cursor()
            resultado = sentencia.var(oracledb.DB_TYPE_VARCHAR)
            mensaje = sentencia.var(oracledb.DB_TYPE_VARCHAR)
            rut_usuario = session["usuario"]
            sentencia.callproc(
                f"{pref}INSERTAR_PRODUCTO",
                (int(productos["codigo"]), productos["nombre"], int(productos["precio"]), int(productos["categoria"]), int(productos["stock"]), rut_usuario, resultado, mensaje)
            )
            # CAMBIO: si falla (ej. ID repetido), carga categorías antes de cerrar para quedar en la vista
            if resultado.getvalue() == "TRUE":
                flash(mensaje.getvalue(), "success")
                sentencia.close()
                conexion.close()
                return redirect(url_for("productos"))
            else:
                sentencia.execute(f"SELECT * FROM {pref}CATEGORIA ORDER BY CODIGO")
                categorias = [fila for fila in sentencia]
                sentencia.close()
                conexion.close()
                flash(mensaje.getvalue(), "danger")
                return render_template("insertar_producto.html", categorias=categorias, rol=rol)
        else:
            flash("No se pudo realizar la conexion", "danger")
            return redirect(url_for("productos"))
    else:
        conexion = conectar_bdd(rol)
        categorias = []
        if conexion:
            sentencia = conexion.cursor()
            sentencia.execute(f"SELECT * FROM {pref}CATEGORIA ORDER BY CODIGO")
            categorias = [fila for fila in sentencia]
            sentencia.close()
            conexion.close()
        return render_template("insertar_producto.html", categorias=categorias, rol=rol)



@app.route("/modificar_producto", methods=["POST", "GET"])
@requiere_mantenedor
def modificar_producto():
    if "usuario" in session and request.method == "POST":
        rol = session.get("rol")
        pref = "SYSTEM." if rol == "MANTENEDOR" else ""
        codigo = request.form["modificar_producto"]
        conexion = conectar_bdd(rol)
        producto = None
        if conexion:
            sentencia = conexion.cursor()
            sentencia.prepare(f"SELECT * FROM {pref}PRODUCTO WHERE CODIGO = :codigo")
            sentencia.execute(None, {'codigo': int(codigo)})
            producto = sentencia.fetchone()
            sentencia.close()
            conexion.close()
        return render_template("modificar_producto.html", producto=producto, rol=rol)
    else:
        return redirect(url_for("productos"))


@app.route("/eliminar_producto", methods=["POST", "GET"])
@requiere_mantenedor
def eliminar_producto():
    if "usuario" in session and request.method == "POST":
        rol = session.get("rol")
        pref = "SYSTEM." if rol == "MANTENEDOR" else ""
        codigo = request.form["eliminar_producto"]
        conexion = conectar_bdd(rol)
        if conexion:
            sentencia = conexion.cursor()
            resultado = sentencia.var(oracledb.DB_TYPE_VARCHAR)
            mensaje = sentencia.var(oracledb.DB_TYPE_VARCHAR)
            rut_usuario = session["usuario"]
            sentencia.callproc(f"{pref}ELIMINAR_PRODUCTO", (int(codigo), rut_usuario, resultado, mensaje))
            sentencia.close()
            conexion.close()
            flash(mensaje.getvalue(), "success" if resultado.getvalue() == "TRUE" else "danger")
        else:
            flash("No se pudo realizar la conexion", "danger")
        return redirect(url_for("productos"))
    else:
        return redirect(url_for("productos"))


@app.route("/guardar_modificar_producto", methods=["POST"])
@requiere_mantenedor
def guardar_modificar_producto():
    rol = session.get("rol")
    pref = "SYSTEM." if rol == "MANTENEDOR" else ""
    codigo = request.form["codigo_producto"]
    nombre = request.form["nombre_producto"]
    precio = request.form["precio_producto"]
    stock = request.form["stock_producto"]
    rut_original = request.form["rut_original"].strip().upper()

    conexion = conectar_bdd(rol)
    if conexion:
        sentencia = conexion.cursor()
        resultado = sentencia.var(oracledb.DB_TYPE_VARCHAR)
        mensaje = sentencia.var(oracledb.DB_TYPE_VARCHAR)
        sentencia.callproc(
            f"{pref}MODIFICAR_PRODUCTO",
            (int(codigo), nombre, int(precio), int(stock), rut_original, resultado, mensaje)
        )
        sentencia.close()
        conexion.close()
        flash(mensaje.getvalue(), "success" if resultado.getvalue() == "TRUE" else "danger")
    else:
        flash("No se pudo realizar la conexion", "danger")
    return redirect(url_for("productos"))


@app.route("/agregar_carrito", methods=["POST"])
@requiere_comprador
def agregar_carrito():
    codigo = str(request.form["codigo_producto"])
    cantidad = int(request.form.get("cantidad", 1))
    if cantidad <= 0:
        flash("La cantidad debe ser mayor a 0.", "danger")
        return redirect(url_for("productos"))
    carrito = session.get("carrito", {})
    # CAMBIO: reemplaza la cantidad del producto en vez de sumarla a la anterior
    carrito[codigo] = cantidad
    session["carrito"] = carrito
    session.modified = True
    # CAMBIO: refleja que el valor en el carrito quedó actualizado
    flash("Cantidad actualizada en el carrito.", "success")
    return redirect(url_for("productos"))

@app.route("/carrito", methods=["GET"])
@requiere_comprador
def ver_carrito():
    rol = session.get("rol")
    pref = "SYSTEM." if rol == "COMPRADOR" else ""
    carrito = session.get("carrito", {})
    items = []
    total = 0
    if carrito:
        conexion = conectar_bdd(rol)
        if conexion:
            sentencia = conexion.cursor()
            for cod_str, cant in carrito.items():
                sentencia.execute(
                    f"SELECT CODIGO, NOMBRE, PRECIO, STOCK FROM {pref}PRODUCTO WHERE CODIGO = :cod",
                    {"cod": int(cod_str)}
                )
                prod = sentencia.fetchone()
                if prod:
                    subtotal = prod[2] * int(cant)
                    total += subtotal
                    items.append({
                        "codigo": prod[0],
                        "nombre": prod[1],
                        "precio": prod[2],
                        "stock": prod[3],
                        "cantidad": int(cant),
                        "subtotal": subtotal
                    })
            sentencia.close()
            conexion.close()
    return render_template("carrito.html", items=items, total=total, total_carrito=sum(int(c) for c in carrito.values()), rol=rol)


@app.route("/eliminar_carrito/<int:codigo>", methods=["POST"])
@requiere_comprador
def eliminar_carrito(codigo):
    carrito = session.get("carrito", {})
    carrito.pop(str(codigo), None)
    session["carrito"] = carrito
    session.modified = True
    return redirect(url_for("ver_carrito"))


@app.route("/vaciar_carrito", methods=["POST"])
@requiere_comprador
def vaciar_carrito():
    session["carrito"] = {}
    session.modified = True
    return redirect(url_for("ver_carrito"))


@app.route("/comprar", methods=["POST"])
@requiere_comprador
def comprar():
    rol = session.get("rol")
    pref = "SYSTEM." if rol == "COMPRADOR" else ""
    carrito = session.get("carrito", {})
    if not carrito:
        flash("El carrito está vacío.", "danger")
        return redirect(url_for("productos"))

    medio_pago = request.form.get("medio_pago", "TARJETA CREDITO").strip().upper()
    numero_tarjeta = "".join(ch for ch in request.form.get("numero_tarjeta", "") if ch.isdigit())
    if "TARJETA" in medio_pago and len(numero_tarjeta) < 12:
        flash("Ingresa un número de tarjeta válido.", "danger")
        return redirect(url_for("ver_carrito"))

    conexion = conectar_bdd(rol)
    if not conexion:
        flash("No se pudo realizar la conexion", "danger")
        return redirect(url_for("ver_carrito"))

    sentencia = conexion.cursor()
    rut_usuario = session["usuario"]
    boletas = []
    # CAMBIO: registra si algún ítem falla para no mostrar boleta ni vaciar el carrito a medias
    error_en_compra = False

    for cod_str, cant in carrito.items():
        sentencia.execute(f"SELECT NVL(MAX(ID_BOLETA), 0) + 1 FROM {pref}BOLETA")
        id_boleta = sentencia.fetchone()[0]
        resultado = sentencia.var(oracledb.DB_TYPE_VARCHAR)
        mensaje = sentencia.var(oracledb.DB_TYPE_VARCHAR)
        sentencia.callproc(
            f"{pref}REALIZAR_COMPRA",
            (id_boleta, rut_usuario, medio_pago, int(cod_str), int(cant), resultado, mensaje)
        )
        if resultado.getvalue() == "TRUE":
            boletas.append(id_boleta)
        else:
            # error_en_compra
            error_en_compra = True
            flash(f"Producto {cod_str}: {mensaje.getvalue()}", "danger")

    # error_en_compra
    if boletas and not error_en_compra:
        placeholders = ",".join([f":b{i}" for i in range(len(boletas))])
        params = {f"b{i}": bid for i, bid in enumerate(boletas)}
        sentencia.execute(f"""
            SELECT B.ID_BOLETA, B.FECHA, B.MEDIO_PAGO, P.NOMBRE, D.CANTIDAD, D.PRECIO_UNITARIO, D.SUBTOTAL
            FROM {pref}BOLETA B
            JOIN {pref}DETALLE_BOLETA D ON B.ID_BOLETA = D.ID_BOLETA
            JOIN {pref}PRODUCTO P ON D.CODIGO_PRODUCTO = P.CODIGO
            WHERE B.ID_BOLETA IN ({placeholders})
            ORDER BY B.ID_BOLETA
        """, params)
        detalles = [fila for fila in sentencia]
        total = sum(fila[6] for fila in detalles)
        session["carrito"] = {}
        session.modified = True
        sentencia.close()
        conexion.close()
        flash("Compra realizada con éxito.", "success")
        return render_template(
            "boleta.html",
            detalles=detalles,
            total=total,
            medio_pago=medio_pago,
            rut_usuario=rut_usuario,
            nombre_usuario=session.get("nombre_usuario"),
            rol=rol
        )

    sentencia.close()
    conexion.close()
    return redirect(url_for("ver_carrito"))


@app.route("/cerrar_sesion")
def cerrar_sesion():
    session.pop("usuario", None)
    session.pop("rol", None)
    session.pop("nombre_usuario", None)
    session.pop("carrito", None)
    return redirect(url_for("inicio"))


def conectar_bdd(rol=None):
    usuarios = {
        "MANTENEDOR": ("USR_MANTENEDOR",  "Mantenedor123!"),
        "COMPRADOR": ("USR_COMPRADOR", "Comprador123!"),
    }
    # >>> COMPLETAR AQUI: poner la clave de SYSTEM (o el usuario por defecto) de su BD
    user, password = usuarios.get(rol, ("SYSTEM", "CLAVE_SYSTEM"))
    try:
        # >>> COMPLETAR AQUI: dejar localhost:1521/xe si es igual en su equipo, o ajustar su dsn
        conexion = oracledb.connect(user=user, password=password, dsn='localhost:1521/xe')
        return conexion
    except oracledb.DatabaseError as e:
        print("Error de conexion:", e)
        return False


if __name__ == "__main__":
    app.run(debug=True)
       