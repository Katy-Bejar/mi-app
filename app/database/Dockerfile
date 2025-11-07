FROM mysql:8.0

#copiar script de inicialización
COPY init.sql /docker-entrypoint-initdb.d/

# Variables de entorno por defecto
#ENV MYSQL_ROOT_PASSWORD=admin123
#ENV MYSQL_DATABASE=miappdb
#ENV MYSQL_USER=root
#ENV MYSQL_PASSWORD=admin123
RUN chmod +x /docker-entrypoint-initdb.d/*.sql
EXPOSE 3306

#el comando por defecto de la imagen ya inicia MySQL


