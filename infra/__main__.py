import json
import pulumi
import pulumi_aws as aws
import pulumi_eks as eks
import pulumi_kubernetes as k8s

project_name = "mi-app"

# Crear VPC y subredes   aislar la app en su propia red
vpc = aws.ec2.Vpc(
    f"{project_name}-vpc",
    cidr_block="10.0.0.0/16",
    enable_dns_hostnames=True,
    enable_dns_support=True,
    tags={"Name": f"{project_name}-vpc"}
)

igw = aws.ec2.InternetGateway(f"{project_name}-igw", vpc_id=vpc.id)

#subredes publ
route_table = aws.ec2.RouteTable(
    f"{project_name}-rt",
    vpc_id=vpc.id,
    routes=[aws.ec2.RouteTableRouteArgs(cidr_block="0.0.0.0/0", gateway_id=igw.id)]
)

azs = ["us-east-1a", "us-east-1b"]
subnets = []
for i, az in enumerate(azs):
    subnet = aws.ec2.Subnet(
        f"{project_name}-subnet-{i}",
        vpc_id=vpc.id,
        cidr_block=f"10.0.{i}.0/24",
        availability_zone=az,
        map_public_ip_on_launch=True, #ip publica automatica para instancias
        tags={"Name": f"{project_name}-subnet-{i}"}
    )
    #conecta cada subred con la tabla de rutas
    aws.ec2.RouteTableAssociation(f"{project_name}-rta-{i}", subnet_id=subnet.id, route_table_id=route_table.id)
    subnets.append(subnet)


# Crear cluster EKS con OIDC
cluster = eks.Cluster(
    f"{project_name}-eks",
    vpc_id=vpc.id,
    subnet_ids=[s.id for s in subnets],
    instance_type="t3.medium",
    desired_capacity=2,
    min_size=1,
    max_size=3,
    version="1.29",
    endpoint_public_access=True, #api server accesible desde internet
    tags={"Project": project_name},
    create_oidc_provider=True  #Habilita identidad IAM para pods
)

# Provider Kubernetes
k8s_provider = k8s.Provider(
    "k8s-provider",
    kubeconfig=cluster.kubeconfig, #credenciales para autenticar
    opts=pulumi.ResourceOptions(depends_on=[cluster])
)

# Crear IAM Role para EBS CSI Driver
def create_ebs_role(oidc_provider):
    # oidc_provider es un OpenIdConnectProvider
    issuer_url = oidc_provider.url  # esto es un Output[str]

    trust_policy = issuer_url.apply(lambda url: json.dumps({
        "Version": "2012-10-17",
        "Statement": [{
            "Effect": "Allow",
            "Principal": {
                "Federated": f"arn:aws:iam::{aws.get_caller_identity().account_id}:oidc-provider/{url.replace('https://','')}"
            },
            "Action": "sts:AssumeRoleWithWebIdentity",
            "Condition": {
                "StringEquals": {
                    f"{url.replace('https://','')}:sub": "system:serviceaccount:kube-system:ebs-csi-controller-sa"
                }
            }
        }]
    }))

    role = aws.iam.Role(
        "eks-ebs-csi-driver-role",
        assume_role_policy=trust_policy
    )
    #adjunta politica administrada por AWS para EBS
    aws.iam.RolePolicyAttachment(
        "eks-ebs-csi-driver-policy-attach",
        role=role.name,
        policy_arn="arn:aws:iam::aws:policy/service-role/AmazonEBSCSIDriverPolicy"
    )

    return role

#Crear el rol pasando el OIDC provider del cluster
ebs_role = cluster.core.oidc_provider.apply(create_ebs_role)


#Crear el Addon del EBS CSI Driver
ebs_csi_addon = aws.eks.Addon(
    "ebs-csi-addon",
    cluster_name=cluster.eks_cluster.name,
    addon_name="aws-ebs-csi-driver",
    service_account_role_arn=ebs_role.arn
)



#Desplegar Helm Chart
app_chart = k8s.helm.v3.Chart(
    "mi-app-chart",
    k8s.helm.v3.LocalChartOpts(
        path="../k8s/mi-app-chart",
        values={
            "backend": {"image": "kyasarin/mi-app-backend", "tag": "latest", "replicaCount": 2},
            "frontend": {"image": "kyasarin/mi-app-frontend", "tag": "latest", "replicaCount": 2},
            "database": {"image": "kyasarin/mi-app-database", "tag": "latest", "name": "mi_app_db", "password": "admin123"}
        }
    ),
    opts=pulumi.ResourceOptions(provider=k8s_provider, depends_on=[ebs_csi_addon])
)


#exportaciones
pulumi.export("cluster_name", cluster.eks_cluster.name)
pulumi.export("kubeconfig", cluster.kubeconfig)
pulumi.export("cluster_endpoint", cluster.eks_cluster.endpoint)

# URL del frontend
from pulumi import Output
def get_frontend_url(resources):
    return resources.apply(lambda res: next(
        (r.status.load_balancer.ingress[0].hostname
         for r in res if isinstance(r, k8s.core.v1.Service) and r.metadata["name"] == "frontend-service"
         and r.status and r.status.load_balancer and r.status.load_balancer.ingress),
        "Esperando LoadBalancer..."
    ))

frontend_url = get_frontend_url(app_chart.resources)
pulumi.export("frontend_url", frontend_url)







#habilita métricas de CPU/memoria para HPA
metrics_server = k8s.yaml.ConfigFile(
    "metrics-server",
    file="https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml",
    opts=pulumi.ResourceOptions(provider=k8s_provider, depends_on=[cluster, ebs_csi_addon])
)

#escala el numero de pods automaticamente segun CPU
frontend_hpa = k8s.autoscaling.v2.HorizontalPodAutoscaler(
    "frontend-hpa",
    metadata=k8s.meta.v1.ObjectMetaArgs(
        name="frontend-hpa",
    ),
    spec=k8s.autoscaling.v2.HorizontalPodAutoscalerSpecArgs(
        scale_target_ref=k8s.autoscaling.v2.CrossVersionObjectReferenceArgs(
            api_version="apps/v1",
            kind="Deployment",
            name="frontend",
        ),
        min_replicas=1,
        max_replicas=10,
        #comportamieniro de escalado
        behavior=k8s.autoscaling.v2.HorizontalPodAutoscalerBehaviorArgs(
            #escala hacia abajo
            scale_down=k8s.autoscaling.v2.HPAScalingRulesArgs(
                stabilization_window_seconds=60, #espera 60s antes de reducir
                policies=[k8s.autoscaling.v2.HPAScalingPolicyArgs(
                    type="Pods",
                    value=1,  #-1 pod a la vez
                    period_seconds=60  #cada 60 seg
                )]
            ),
            #escala hacia arriba
            scale_up=k8s.autoscaling.v2.HPAScalingRulesArgs(
                stabilization_window_seconds=30, #espera solo 30s
                policies=[k8s.autoscaling.v2.HPAScalingPolicyArgs(
                    type="Pods",
                    value=2,  #+2 pods a la vez
                    period_seconds=30
                )]
            )
        ),
        # metrica pa escalar
        metrics=[k8s.autoscaling.v2.MetricSpecArgs(
            type="Resource",
            resource=k8s.autoscaling.v2.ResourceMetricSourceArgs(
                name="cpu",
                target=k8s.autoscaling.v2.MetricTargetArgs(
                    type="Utilization",
                    average_utilization=70 #escala si CPU > 70%
                )
            )
        )]
    ),
    opts=pulumi.ResourceOptions(provider=k8s_provider, depends_on=[metrics_server, ebs_csi_addon])
)

# Agrega esto junto con tu frontend_hpa
backend_hpa = k8s.autoscaling.v2.HorizontalPodAutoscaler(
    "backend-hpa",
    metadata=k8s.meta.v1.ObjectMetaArgs(name="backend-hpa"),
    spec=k8s.autoscaling.v2.HorizontalPodAutoscalerSpecArgs(
        scale_target_ref=k8s.autoscaling.v2.CrossVersionObjectReferenceArgs(
            api_version="apps/v1",
            kind="Deployment", 
            name="backend",
        ),
        min_replicas=2,
        max_replicas=5,
        metrics=[k8s.autoscaling.v2.MetricSpecArgs(
            type="Resource",
            resource=k8s.autoscaling.v2.ResourceMetricSourceArgs(
                name="cpu",
                target=k8s.autoscaling.v2.MetricTargetArgs(
                    type="Utilization",
                    average_utilization=50
                )
            )
        )]
    ),
    opts=pulumi.ResourceOptions(provider=k8s_provider, depends_on=[metrics_server])
)

# ----Deployment de prueba para generar carga de CPU----
cpu_load_test = k8s.apps.v1.Deployment(
    "cpu-load-test",
    metadata=k8s.meta.v1.ObjectMetaArgs(name="cpu-load-test"),
    spec=k8s.apps.v1.DeploymentSpecArgs(
        replicas=1,
        selector=k8s.meta.v1.LabelSelectorArgs(match_labels={"app": "cpu-load-test"}),
        template=k8s.core.v1.PodTemplateSpecArgs(
            metadata=k8s.meta.v1.ObjectMetaArgs(labels={"app": "cpu-load-test"}),
            spec=k8s.core.v1.PodSpecArgs(
                containers=[k8s.core.v1.ContainerArgs(
                    name="cpu-burn",
                    image="busybox",
                    args=["sh","-c","while true; do :; done"],
                    resources=k8s.core.v1.ResourceRequirementsArgs(
                        requests={"cpu":"100m"},
                        limits={"cpu":"500m"}
                    )
                )]
            )
        )
    ),
    opts=pulumi.ResourceOptions(provider=k8s_provider, depends_on=[metrics_server])
)


#hace que tu app sea accesible desde internet
frontend_alb = k8s.core.v1.Service(
    "frontend-alb",
    metadata=k8s.meta.v1.ObjectMetaArgs(
        name="frontend-alb",
        annotations={
            "service.beta.kubernetes.io/aws-load-balancer-type": "alb",
            "service.beta.kubernetes.io/aws-load-balancer-scheme": "internet-facing",
            "alb.ingress.kubernetes.io/target-type": "ip"
        }
    ),
    spec=k8s.core.v1.ServiceSpecArgs(
        type="LoadBalancer",
        selector={"app": "frontend"},
        ports=[k8s.core.v1.ServicePortArgs(
            port=80,
            target_port=80,
            protocol="TCP"
        )]
    ),
    opts=pulumi.ResourceOptions(provider=k8s_provider)
)
