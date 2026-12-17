from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, status
from src.services import OllamaService
from ollama import ListResponse
from src.schemas import (
    ImportModelRequest,
    LocalWeightsList,
    ModelJobAccepted,
    OllamaModelName,
    OllamaModelData,
    OllamaModelsList,
    OllamaQueueDetails,
)
from src.utils.exceptions import (
    InvalidModelNameException,
    InvalidWeightsFileException,
    ModelAlreadyDownloadedException,
    ModelAlreadyDownloadingException,
    WeightsFileNotFoundException,
)

router = APIRouter()


@router.get(
    "/ollama/models", response_model=OllamaModelsList, operation_id="GetModelsList"
)
async def get_models_list():
    try:
        return await OllamaService.get_models_list()
    except Exception as e:
        print(e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Could not return all models",
        )


@router.post(
    "/ollama/model",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=ModelJobAccepted,
    operation_id="DownloadOllamaModel",
)
async def post_ollama_model(data: OllamaModelName):
    try:
        name = await OllamaService.download_model(data.model_name)
        return ModelJobAccepted(
            status="pending",
            message=f"Download initiated for {name}",
            model_name=name,
        )
    except InvalidModelNameException as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(e),
        )
    except (ModelAlreadyDownloadingException, ModelAlreadyDownloadedException) as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(e),
        )
    except Exception as e:
        print(e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Could not download model: {data.model_name}",
        )


@router.post(
    "/ollama/model/import",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=ModelJobAccepted,
    operation_id="ImportOllamaModel",
)
async def post_ollama_model_import(data: ImportModelRequest):
    """Queues a local .gguf from the models folder to be registered under model_name."""
    try:
        name = await OllamaService.import_model(data.model_name, data.weights_file)
        return ModelJobAccepted(
            status="pending",
            message=f"Import initiated for {name}",
            model_name=name,
        )
    except InvalidModelNameException as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(e),
        )
    except InvalidWeightsFileException as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except WeightsFileNotFoundException as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except (ModelAlreadyDownloadingException, ModelAlreadyDownloadedException) as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(e),
        )
    except Exception as e:
        print(e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Could not import model: {data.model_name}",
        )


@router.get(
    "/ollama/local_weights",
    response_model=LocalWeightsList,
    operation_id="GetLocalWeights",
)
async def get_local_weights():
    """Lists the .gguf weights files available in the models folder for import."""
    try:
        return OllamaService.get_local_weights()
    except Exception as e:
        print(e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not list local weights",
        )


@router.delete(
    "/ollama/model", status_code=status.HTTP_200_OK, operation_id="DeleteModel"
)
async def delete_model(data: OllamaModelName):
    try:
        await OllamaService.delete_model(data.model_name)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Could not delete model: {data.model_name}",
        )


@router.get(
    "/ollama/downloadable_models",
    response_model=OllamaModelsList,
    operation_id="GetDownloadableModels",
)
async def get_ollama_downloadable_models(request: Request):
    models: list[OllamaModelData] = request.app.state.ollama_models
    return OllamaModelsList(models=models)


@router.get(
    "/ollama/download_queue",
    response_model=OllamaQueueDetails,
    operation_id="GetOllamaDownloadQueueDetails",
)
async def get_ollama_download_queue_details():
    return OllamaService.get_download_queue()
