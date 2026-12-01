import requests

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
TIMEOUT = 10

class WeatherError(Exception):
    def __init__(self, message, status_code=502):
            super().__init__(message)
            self.status_code = status_code

def request_json(url, params):
    try:
        response = requests.get(
            url,
            params=params,
            timeout=TIMEOUT
        )

        response.raise_for_status()
        return response.json()

    except requests.exceptions.Timeout:
        raise WeatherError(
            "Перевищено час очікування", 504
        )

    except requests.exceptions.ConnectionError:
        raise WeatherError(
            "Сервіс погоди недоступний", 503
        )

    except requests.exceptions.HTTPError as error:
        if error.response.status_code >= 500:
            raise WeatherError(
                "Помилка зовнішнього сервера", 503
            )

        raise WeatherError(
            "Некоректний запит до сервісу погоди", 502
        )

    except requests.exceptions.JSONDecodeError:
        raise WeatherError(
                    "Некоректний формат відповіді", 502
        )

    except requests.exceptions.RequestException:
        raise WeatherError(
                    "Помилка отримання даних", 502
        )
        
def find_city(name: str):
    if not name.strip():
        raise WeatherError("Введіть назву міста", 400)

    data = request_json(
        GEOCODING_URL,
        {
            "name": name.strip(),
            "count": 1,
            "language": "uk",
            "format": "json"
        }
    )

    try:
        results = data.get("results", [])

        if not results:
            raise WeatherError("Місто не знайдено", 404)

        location = results[0]

        return {
            "name": location["name"],
            "latitude": location["latitude"],
            "longitude": location["longitude"]
        }

    except (KeyError, TypeError, AttributeError, IndexError):
        raise WeatherError(
            "Неповні дані про місто", 502
        )

def get_current_weather(city: str):
    location = find_city(city)

    data = request_json(
        FORECAST_URL,
        {
            "latitude": location["latitude"],
            "longitude": location["longitude"],
            "current": "temperature_2m,wind_speed_10m"
        }
    )

    try:
        current = data["current"]

        return {
            "city": location["name"],
            "temperature": current["temperature_2m"],
            "wind_speed": current["wind_speed_10m"]
        }

    except (KeyError, TypeError):
        raise WeatherError(
            "Неповні дані про погоду", 502
        )