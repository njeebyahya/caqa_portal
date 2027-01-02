import importlib.util
import os
from pathlib import Path
from urllib.parse import parse_qs, urlparse

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', 'django-insecure-caqa-yemen-accreditation-system-secret-key-2026')

DEBUG = os.environ.get('DJANGO_DEBUG', 'True').lower() in ('true', '1')

allowed_hosts_env = os.environ.get('DJANGO_ALLOWED_HOSTS')
if allowed_hosts_env:
    ALLOWED_HOSTS = [h.strip() for h in allowed_hosts_env.split(',') if h.strip()]
else:
    ALLOWED_HOSTS = ['*'] if DEBUG else ['127.0.0.1', 'localhost']

RENDER_EXTERNAL_HOSTNAME = os.environ.get('RENDER_EXTERNAL_HOSTNAME', '').strip()
if RENDER_EXTERNAL_HOSTNAME and RENDER_EXTERNAL_HOSTNAME not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)

CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get('DJANGO_CSRF_TRUSTED_ORIGINS', '').split(',')
    if origin.strip()
]
if RENDER_EXTERNAL_HOSTNAME:
    _render_origin = f'https://{RENDER_EXTERNAL_HOSTNAME}'
    if _render_origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(_render_origin)

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    
    # Custom Apps
    'apps.accounts',
    'apps.institutions',
    'apps.standards',
    'apps.accreditation',
    'apps.site_visits',
    'apps.decisions',
    'apps.surveillance',
    'apps.operations',
    'apps.grievances',
    'apps.assistant',
]

_HAS_WHITENOISE = importlib.util.find_spec('whitenoise') is not None

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    *( ['whitenoise.middleware.WhiteNoiseMiddleware'] if _HAS_WHITENOISE else [] ),
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'apps.accounts.middleware.SystemSecurityEnforcementMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'caqa_core.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'apps.accounts.context_processors.user_role_context',
                'apps.accounts.context_processors.branding_context',
                'apps.decisions.context_processors.news_ticker_context',
            ],
        },
    },
]

WSGI_APPLICATION = 'caqa_core.wsgi.application'

# ==============================================================================
# Database Configuration (DATABASE_URL / Neon PostgreSQL / SQLite Local Fallback)
# ==============================================================================
_database_url = os.environ.get('DATABASE_URL', '').strip()
_db_engine_env = os.environ.get('DB_ENGINE', '').strip().lower()
_pg_name = os.environ.get('POSTGRES_DB', '').strip()

if _database_url:
    _is_pooled_neon = '-pooler.' in _database_url
    _default_conn_max_age = '0' if _is_pooled_neon else '60'
    if importlib.util.find_spec('dj_database_url') is not None:
        import dj_database_url
        _db_cfg = dj_database_url.parse(
            _database_url,
            conn_max_age=int(os.environ.get('DB_CONN_MAX_AGE', _default_conn_max_age)),
            conn_health_checks=True,
            ssl_require=os.environ.get('DB_SSL_REQUIRE', 'True').lower() in ('true', '1'),
        )
        if _is_pooled_neon:
            _db_cfg['DISABLE_SERVER_SIDE_CURSORS'] = True
        DATABASES = {'default': _db_cfg}
    else:
        _parsed = urlparse(_database_url)
        _qs = parse_qs(_parsed.query)
        _pg_opts = {
            'connect_timeout': int(os.environ.get('DB_CONNECT_TIMEOUT', '10')),
            'sslmode': (_qs.get('sslmode', ['require'])[0] or 'require'),
        }
        _db_cfg = {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': _parsed.path.lstrip('/'),
            'USER': _parsed.username or '',
            'PASSWORD': _parsed.password or '',
            'HOST': _parsed.hostname or '127.0.0.1',
            'PORT': str(_parsed.port or 5432),
            'CONN_MAX_AGE': int(os.environ.get('DB_CONN_MAX_AGE', _default_conn_max_age)),
            'CONN_HEALTH_CHECKS': True,
            'OPTIONS': _pg_opts,
        }
        if _is_pooled_neon:
            _db_cfg['DISABLE_SERVER_SIDE_CURSORS'] = True
        DATABASES = {'default': _db_cfg}
elif _db_engine_env in ('postgres', 'postgresql', 'pgsql') or _pg_name:
    _pg_options = {'connect_timeout': int(os.environ.get('DB_CONNECT_TIMEOUT', '10'))}
    _pg_sslmode = os.environ.get('DB_SSLMODE', '').strip()
    if _pg_sslmode:
        _pg_options['sslmode'] = _pg_sslmode
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': _pg_name or 'caqa_portal',
            'USER': os.environ.get('POSTGRES_USER', 'caqa_user'),
            'PASSWORD': os.environ.get('POSTGRES_PASSWORD', ''),
            'HOST': os.environ.get('POSTGRES_HOST', '127.0.0.1'),
            'PORT': os.environ.get('POSTGRES_PORT', '5432'),
            'CONN_MAX_AGE': int(os.environ.get('DB_CONN_MAX_AGE', '60')),
            'CONN_HEALTH_CHECKS': True,
            'OPTIONS': _pg_options,
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / os.environ.get('SQLITE_DB_NAME', 'caqa_db.sqlite3'),
            'OPTIONS': {
                'timeout': int(os.environ.get('SQLITE_TIMEOUT', '20')),
            },
        }
    }

# ==============================================================================
# Caching & Sessions (Redis Production-Ready / Local Memory Fallback)
# ==============================================================================
_redis_url = os.environ.get('REDIS_URL', '').strip()
if _redis_url:
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.redis.RedisCache',
            'LOCATION': _redis_url,
            'TIMEOUT': int(os.environ.get('CACHE_DEFAULT_TIMEOUT', '300')),
            'KEY_PREFIX': 'caqa',
        }
    }
    SESSION_ENGINE = 'django.contrib.sessions.backends.cached_db'
else:
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'caqa-portal-local-cache',
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
        'OPTIONS': {'min_length': 8},
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

# Security Hardening (Modern Standards compliant with Django 5 & OWASP)
# Note: SECURE_BROWSER_XSS_FILTER is obsolete/deprecated in modern browsers. Protection relies on auto-escaping & CSP.
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_HTTPONLY = False  # Allows standard AJAX CSRF reading

# SSL & HTTPS configurations (Driven by environment variables for production readiness)
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
ENABLE_SSL = os.environ.get('DJANGO_ENABLE_SSL', 'False').lower() in ('true', '1')
if ENABLE_SSL and not DEBUG:
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = int(os.environ.get('DJANGO_HSTS_SECONDS', '31536000'))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True

AUTH_USER_MODEL = 'accounts.User'

LOGIN_URL = 'accounts:login'
LOGIN_REDIRECT_URL = 'core_dashboard'
LOGOUT_REDIRECT_URL = 'accounts:login'

LANGUAGE_CODE = 'ar'
TIME_ZONE = 'Asia/Aden'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'
if _HAS_WHITENOISE and not DEBUG:
    STORAGES = {
        'default': {
            'BACKEND': 'django.core.files.storage.FileSystemStorage',
        },
        'staticfiles': {
            'BACKEND': 'whitenoise.storage.CompressedStaticFilesStorage',
        },
    }

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

# Large batch forms (Opening 2023: 126 indicators + 190 evidences; Institutional 2022: 305 evidences + 100 indicators)
DATA_UPLOAD_MAX_NUMBER_FILES = int(os.environ.get('DATA_UPLOAD_MAX_NUMBER_FILES', '1000'))
DATA_UPLOAD_MAX_NUMBER_FIELDS = int(os.environ.get('DATA_UPLOAD_MAX_NUMBER_FIELDS', '15000'))
DATA_UPLOAD_MAX_MEMORY_SIZE = int(os.environ.get('DATA_UPLOAD_MAX_MEMORY_SIZE', str(50 * 1024 * 1024)))

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
