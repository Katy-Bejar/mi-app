#!/bin/bash
echo "INICIANDO PRUEBA DE AUTO-ESCALADO..."

echo "1. Estado inicial del cluster:"
kubectl get nodes
echo ""

echo "2. HPAs actuales:"
kubectl get hpa
echo ""

echo "3. Pods de test de carga:"
kubectl get pods -l app=cpu-load-test-deployment
echo ""

echo "4. Generando carga... (escalando a 5 réplicas)"
kubectl scale deployment cpu-load-test-deployment --replicas=5
echo ""

echo "5. Monitoreando auto-escalado por 2 minutos..."
for i in {1..8}; do
    echo "--- Intervalo $i (segundos $((i*15))) ---"
    echo "HPAs:"
    kubectl get hpa
    echo "Pods frontend: $(kubectl get pods -l app=frontend 2>/dev/null | grep Running | wc -l || echo 0)"
    echo "Pods backend: $(kubectl get pods -l app=backend 2>/dev/null | grep Running | wc -l || echo 0)"
    echo "Pods test: $(kubectl get pods -l app=cpu-load-test-deployment 2>/dev/null | grep Running | wc -l || echo 0)"
    sleep 15
done

echo "6. Reduciendo carga..."
kubectl scale deployment cpu-load-test-deployment --replicas=1
echo ""

echo "7. Estado final:"
kubectl get hpa
echo ""

echo "Prueba completada"