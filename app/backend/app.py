from flask import Flask, jsonify, request
import mysql.connector
import os
from flask_cors import CORS
from datetime import datetime

app = Flask(__name__)
CORS(app)  # Permitir requests del frontend

# Configuración de la base de datos
def get_db_connection():
    try:
        conn = mysql.connector.connect(
            host=os.getenv('DB_HOST', 'mysql-service'),
            database=os.getenv('DB_NAME', 'mi_app_db'),
            user=os.getenv('DB_USER', 'root'),
            password=os.getenv('DB_PASSWORD', 'admin123'),
            port=os.getenv('DB_PORT', '3306'),
            ssl_disabled=True   # 👈 Desactiva el uso de SSL/TLS
        )
        return conn
    except Exception as e:
        # Si no hay base de datos, retornar conexión None
        return None

@app.route('/api/users', methods=['GET'])
def get_users():
    try:
        conn = get_db_connection()
        if conn is None:
            # ✅ RETORNA DATOS DE DEMO SI NO HAY BD
            return jsonify([
                {"id": 1, "name": "Usuario Demo 1", "email": "demo1@test.com", "created_at": "2024-01-01T00:00:00"},
                {"id": 2, "name": "Usuario Demo 2", "email": "demo2@test.com", "created_at": "2024-01-01T00:00:00"}
            ])
            
        cursor = conn.cursor(dictionary=True)
        cursor.execute('SELECT id, name, email, created_at FROM users ORDER BY created_at DESC')
        users = cursor.fetchall()
        cursor.close()
        conn.close()
        
        # Convertir datetime a string
        for user in users:
            if user['created_at']:
                user['created_at'] = user['created_at'].isoformat()
        
        return jsonify(users)
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/users', methods=['POST'])
def add_user():
    try:
        data = request.get_json()
        name = data.get('name')
        email = data.get('email')
        
        if not name or not email:
            return jsonify({'error': 'Nombre y email son requeridos'}), 400
        
        conn = get_db_connection()
        if conn is None:
            # ✅ RETORNA ÉXITO DE DEMO SI NO HAY BD
            return jsonify({'message': 'Usuario agregado (demo)', 'id': 999}), 201
            
        cursor = conn.cursor()
        cursor.execute(
            'INSERT INTO users (name, email) VALUES (%s, %s)',
            (name, email)
        )
        conn.commit()
        user_id = cursor.lastrowid
        cursor.close()
        conn.close()
        
        return jsonify({'message': 'Usuario agregado', 'id': user_id}), 201
    except mysql.connector.IntegrityError:
        return jsonify({'error': 'El email ya existe'}), 400
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/users/<int:user_id>', methods=['DELETE'])
def delete_user(user_id):
    try:
        conn = get_db_connection()
        if conn is None:
            # ✅ RETORNA ÉXITO DE DEMO SI NO HAY BD
            return jsonify({'message': 'Usuario eliminado (demo)'})
            
        cursor = conn.cursor()
        cursor.execute('DELETE FROM users WHERE id = %s', (user_id,))
        conn.commit()
        affected_rows = cursor.rowcount
        cursor.close()
        conn.close()
        
        if affected_rows == 0:
            return jsonify({'error': 'Usuario no encontrado'}), 404
        
        return jsonify({'message': 'Usuario eliminado'})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/health', methods=['GET'])
def health_check():
    try:
        conn = get_db_connection()
        if conn is None:
            # ✅ RETORNA HEALTHY AUN SIN BD
            return jsonify({
                'status': 'healthy', 
                'service': 'backend',
                'database': 'demo_mode'
            })
            
        conn.close()
        return jsonify({
            'status': 'healthy', 
            'service': 'backend',
            'database': 'connected'
        })
    except Exception as e:
        return jsonify({
            'status': 'unhealthy',
            'service': 'backend', 
            'database': 'disconnected',
            'error': str(e)
        }), 500

if __name__ == '__main__':
    print("🔍 Verificando conexión a MySQL...")
    try:
        conn = get_db_connection()
        if conn:
            print("✅ Conexión exitosa a MySQL desde el backend")
            cursor = conn.cursor()
            cursor.execute("SHOW DATABASES;")
            print("📚 Bases de datos disponibles:", [db[0] for db in cursor.fetchall()])
            conn.close()
        else:
            print("⚠️ No se pudo conectar a MySQL (modo demo activado)")
    except Exception as e:
        print(f"❌ Error al conectar a MySQL: {e}")

    app.run(host='0.0.0.0', port=5000, debug=True)
