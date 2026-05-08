import aws_cdk as cdk

# Importamos los 3 stacks que vamos a crear
from infra.core_stack import CoreStack
from infra.persistence_stack import PersistenceStack
from infra.api_stack import ApiStack

# Creamos la "aplicación" CDK
app = cdk.App()

# Registramos cada stack dentro de la app
core = CoreStack(app, "CoreStack")
persistence = PersistenceStack(app, "PersistenceStack")
# ApiStack recibe persistence para conocer el nombre de la tabla
api = ApiStack(app, "ApiStack", persistence_stack=persistence)

# Le decimos a CDK que genere los archivos de despliegue
app.synth()