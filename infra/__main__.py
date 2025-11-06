import pulumi
import pulumi_aws as aws
import pulumi_eks as eks
import pulumi_kubernetes as k8s

project_name = "mi-app"

# 1️⃣ Crear VPC administrada por AWS (usa defaults, más rápido)
vpc = aws.ec2.Vpc(
    f"{project_name}-vpc",
    cidr_block="10.0.0.0/16",
    enable_dns_hostnames=True,
    enable_dns_support=True,
    tags={"Name": f"{project_name}-vpc"}
)

igw = aws.ec2.InternetGateway(f"{project_name}-igw", vpc_id=vpc.id)

route_table = aws.ec2.RouteTable(
    f"{project_name}-rt",
    vpc_id=vpc.id,
    routes=[aws.ec2.RouteTableRouteArgs(
        cidr_block="0.0.0.0/0",
        gateway_id=igw.id,
    )]
)

# 2️⃣ Crear subredes públicas (2 zonas de disponibilidad)
azs = ["us-east-1a", "us-east-1b"]
subnets = []
for i, az in enumerate(azs):
    subnet = aws.ec2.Subnet(
        f"{project_name}-subnet-{i}",
        vpc_id=vpc.id,
        cidr_block=f"10.0.{i}.0/24",
        availability_zone=az,
        map_public_ip_on_launch=True,
        tags={"Name": f"{project_name}-subnet-{i}"}
    )
    aws.ec2.RouteTableAssociation(f"{project_name}-rta-{i}", subnet_id=subnet.id, route_table_id=route_table.id)
    subnets.append(subnet)

# 3️⃣ Crear cluster EKS con Pulumi-EKS (simplifica roles y policies)
cluster = eks.Cluster(
    f"{project_name}-eks",
    vpc_id=vpc.id,
    subnet_ids=[s.id for s in subnets],
    instance_type="t3.medium",
    desired_capacity=2,
    min_size=1,
    max_size=3,
    version="1.29",
    endpoint_public_access=True,
    tags={"Project": project_name},
)

# 4️⃣ Conectar provider Kubernetes
k8s_provider = k8s.Provider(
    "k8s-provider",
    kubeconfig=cluster.kubeconfig,
    opts=pulumi.ResourceOptions(depends_on=[cluster])
)

# 5️⃣ Desplegar tu Helm Chart local
app_chart = k8s.helm.v3.Chart(
    "mi-app-chart",
    k8s.helm.v3.LocalChartOpts(
        path="../k8s/mi-app-chart",
        values={
            "backend": {
                "image": "kyasarin/mi-app-backend",
                "tag": "latest",
                "replicaCount": 2
            },
            "frontend": {
                "image": "kyasarin/mi-app-frontend",
                "tag": "latest",
                "replicaCount": 2
            },
            "database": {
                "image": "kyasarin/mi-app-database",
                "tag": "latest",
                "name": "miappdb",
                "password": "admin123"
            }
        }
    ),
    opts=pulumi.ResourceOptions(provider=k8s_provider)
)



# --- Exportaciones ---
pulumi.export("cluster_name", cluster.eks_cluster.name)
pulumi.export("kubeconfig", cluster.kubeconfig)
pulumi.export("cluster_endpoint", cluster.eks_cluster.endpoint)

# --- Obtener el servicio frontend creado por el Helm Chart ---
frontend_service = app_chart.get_resource("v1/Service", "frontend-service")

# --- Exportar nombre del servicio ---
if frontend_service is not None:
    pulumi.export(
        "frontend_service_name",
        frontend_service.metadata.apply(lambda m: m.name)
    )

    # --- Exportar URL del LoadBalancer (si aplica) ---
    pulumi.export(
        "frontend_url",
        frontend_service.status.apply(
            lambda s: (
                s.load_balancer.ingress[0].hostname
                if s and s.load_balancer and s.load_balancer.ingress
                else "Esperando LoadBalancer..."
            )
        ),
    )
else:
    pulumi.export("frontend_service_name", "No encontrado")
    pulumi.export("frontend_url", "No disponible")
