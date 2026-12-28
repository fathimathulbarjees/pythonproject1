
import json,hashlib,secrets
import os


from bson import ObjectId
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.contrib.auth.hashers import make_password, check_password
from pydantic import ValidationError,TypeAdapter, EmailStr
from .models import RegisterUser, LoginUser, Venue,RegistrationFieldUpdate
from django.conf import settings
from django.core.files.storage import FileSystemStorage

from database import (
    users_collection,
    roles_collection,
    user_roles_collection,
    permissions_collection,
    role_permissions_collection,
    venues_collection,
  
)



def home(request):
    return JsonResponse({
        "status": "success",
        "message": "Sport Project API Running Successfully"
    })

REGISTRATION_FIELDS = [
    "username",
    "profile_photo",
    "email",
    "gender",
    "phone_number",
    "password",
    "place",
    "address",
    "role"
]

ALLOWED_ROLES = ["customer", "owner"]



@csrf_exempt
def register(request):

    if request.method != "POST":
        return JsonResponse({
            "error": "POST method required"
        }, status=405)

    try:
        data = json.loads(request.body)

        # 1. Get existing registration from session
        registration_id = request.session.get("registration_id")

        user = None

        if registration_id:
            user = users_collection.find_one({
                "_id": ObjectId(registration_id),
                "registration_status": "in_progress"
            })

        # 2. Start new registration if no draft exists
        if not user:

            username = data.get("username")

            if not isinstance(username, str) or not username.strip():
                return JsonResponse({
                    "error": "Username is required"
                }, status=400)

            username = username.strip()

            existing_user = users_collection.find_one({
                "username": username
            })

            if existing_user:
                return JsonResponse({
                    "error": "Username already exists"
                }, status=400)

            result = users_collection.insert_one({
                "username": username,
                "registration_status": "in_progress",
                "completed_fields": ["username"]
            })

            registration_id = str(result.inserted_id)

            request.session["registration_id"] = registration_id

            user = users_collection.find_one({
                "_id": result.inserted_id
            })

        # 3. Update submitted fields
        update_data = {}

        for field in REGISTRATION_FIELDS:

            if field not in data:
                continue

            value = data[field]

            if not isinstance(value, str) or not value.strip():
                return JsonResponse({
                    "error": field + " is required"
                }, status=400)

            value = value.strip()

            # Email validation
            if field == "email":
                value = str(
                    TypeAdapter(EmailStr).validate_python(value)
                )

            # Role validation
            if field == "role":
                value = value.lower()

                if value not in ALLOWED_ROLES:
                    return JsonResponse({
                        "error": "Only customer and owner roles are allowed"
                    }, status=400)

            # Duplicate username and email check
            if field in ["username", "email"]:

                existing = users_collection.find_one({
                    field: value,
                    "_id": {"$ne": user["_id"]}
                })

                if existing:
                    return JsonResponse({
                        "error": field + " already exists"
                    }, status=400)

            # Password hashing
            if field == "password":
                value = make_password(value)

            update_data[field] = value

        # 4. Save fields in same user document
        if update_data:

            users_collection.update_one(
                {"_id": user["_id"]},
                {
                    "$set": update_data,
                    "$addToSet": {
                        "completed_fields": {
                            "$each": list(update_data.keys())
                        }
                    }
                }
            )

        # 5. Check completed fields
        updated_user = users_collection.find_one({
            "_id": user["_id"]
        })

        completed_fields = updated_user.get(
            "completed_fields", []
        )

        next_field = None

        for field in REGISTRATION_FIELDS:

            if field not in completed_fields:
                next_field = field
                break

        # 6. Registration completed
        if next_field is None:

            role = roles_collection.find_one({
                "role_name": updated_user["role"]
            })

            if not role:
                role_result = roles_collection.insert_one({
                    "role_name": updated_user["role"]
                })

                role_id = str(role_result.inserted_id)

            else:
                role_id = str(role["_id"])

            user_roles_collection.update_one(
                {"user_id": registration_id},
                {
                    "$set": {
                        "role_id": role_id
                    }
                },
                upsert=True
            )

            users_collection.update_one(
                {"_id": user["_id"]},
                {
                    "$set": {
                        "registration_status": "completed",
                        "current_field": None
                    }
                }
            )

            request.session.pop("registration_id", None)

            return JsonResponse({
                "message": "Registration Successfully",
                "registration_status": "completed"
            }, status=201)

        # 7. Registration still in progress
        users_collection.update_one(
            {"_id": user["_id"]},
            {
                "$set": {
                    "registration_status": "in_progress",
                    "current_field": next_field
                }
            }
        )

        return JsonResponse({
            "message": "Registration saved successfully",
            "registration_status": "in_progress"
        }, status=200)

    except (ValidationError, ValueError) as e:
        return JsonResponse({
            "error": str(e)
        }, status=400)

    except json.JSONDecodeError:
        return JsonResponse({
            "error": "Invalid JSON data"
        }, status=400)

    except Exception as e:
        return JsonResponse({
            "error": str(e)
        }, status=500)




# LOGIN
@csrf_exempt
def login(request):

    if request.method != "POST":
        return JsonResponse({
            "error": "POST method required"
        }, status=405)

    try:
        # 1. Get data from Postman
        data = json.loads(request.body)

        # 2. Validate username and password
        user = LoginUser(**data)

        # 3. Find user
        result = users_collection.find_one({
            "username": user.username
        })

        # 4. Check username and password
        if not result or not check_password(
            user.password,
            result.get("password", "")
        ):
            return JsonResponse({
                "message": "Invalid Username or Password"
            }, status=401)

        # 5. Check registration completion
        registration_status = result.get(
            "registration_status", "in_progress"
        )

        if registration_status != "completed":
            return JsonResponse({
                "message": "Please complete your registration first",
                "registration_status": registration_status,
                "current_field": result.get("current_field")
            }, status=403)

        # 6. Get user ID
        user_id = str(result["_id"])

        # 7. Find assigned roles
        assigned_roles = user_roles_collection.find({
            "user_id": user_id
        })

        role_names = []

        # 8. Get role names
        for user_role in assigned_roles:

            role = roles_collection.find_one({
                "_id": ObjectId(user_role["role_id"])
            })

            if role:
                role_names.append(role["role_name"])

        # 9. Create login session
        request.session["user_id"] = user_id
        request.session["username"] = user.username
        request.session["roles"] = role_names

        # 10. Successful response
        return JsonResponse({
            "message": "Login Successfully",
            "username": user.username,
            "roles": role_names,
            "registration_status": registration_status
        }, status=200)

    except ValidationError as e:
        return JsonResponse({
            "error": e.errors()
        }, status=400)

    except json.JSONDecodeError:
        return JsonResponse({
            "error": "Invalid JSON data"
        }, status=400)

    except Exception as e:
        return JsonResponse({
            "error": str(e)
        }, status=500)
# LOGOUT
@csrf_exempt
def logout(request):

    if request.method != "POST":
        return JsonResponse({
            "error": "POST method required"
        }, status=405)

    if request.session.get("user_id"):

        username = request.session.get("username")

        request.session.flush()

        return JsonResponse({
            "message": "Logout Successfully",
            "username": username
        }, status=200)

    return JsonResponse({
        "message": "User Not Logged In"
    }, status=401)


# PROFILE
@csrf_exempt
def profile(request, username):

    if request.method != "GET":
        return JsonResponse({
            "error": "GET method required"
        }, status=405)

    try:
        user_data = users_collection.find_one(
            {"username": username},
            {
                "password": 0,
                "registration_status": 0,
                "completed_fields": 0,
                "current_field": 0
            }
        )

        if user_data:
            user_data["_id"] = str(user_data["_id"])

            return JsonResponse({
                "profile": user_data
            }, status=200)

        return JsonResponse({
            "message": "User not found"
        }, status=404)

    except Exception as e:
        return JsonResponse({
            "error": str(e)
        }, status=500)

# PROFILE UPDATE
@csrf_exempt
def profile_update(request, username):

    # Check login
    user_id = request.session.get("user_id")

    if not user_id:
        return JsonResponse({
            "error": "Please login first"
        }, status=401)

    # Check same user
    if request.session.get("username") != username:
        return JsonResponse({
            "error": "You can update only your own profile"
        }, status=403)

    # Check method
    if request.method not in ["PUT", "POST"]:
        return JsonResponse({
            "error": "PUT method required"
        }, status=405)

    try:
        data = json.loads(request.body)

        allowed_fields = [
            "email",
            "gender",
            "phone_number",
            "place",
            "address"
        ]

        update_data = {}

        for field in allowed_fields:
            if field in data:
                update_data[field] = data[field]

        # Password update
        if data.get("password"):
            update_data["password"] = make_password(data["password"])

        if not update_data:
            return JsonResponse({
                "error": "No valid fields to update"
            }, status=400)

        # Check duplicate email
        if "email" in update_data:
            existing_email = users_collection.find_one({
                "email": update_data["email"],
                "username": {"$ne": username}
            })

            if existing_email:
                return JsonResponse({
                    "error": "Email already exists"
                }, status=400)

        result = users_collection.update_one(
            {"username": username},
            {"$set": update_data}
        )

        if result.matched_count == 0:
            return JsonResponse({
                "error": "User not found"
            }, status=404)

        return JsonResponse({
            "message": "Profile updated successfully"
        }, status=200)

    except Exception as e:
        return JsonResponse({
            "error": str(e)
        }, status=400)

def check_owner_role(request):

    user_id = request.session.get("user_id")

    if not user_id:
        return False

    owner_role = roles_collection.find_one({
        "role_name": "owner"
    })

    if not owner_role:
        return False

    assigned_role = user_roles_collection.find_one({
        "user_id": user_id,
        "role_id": str(owner_role["_id"])
    })

    if assigned_role:
        return True

    return False



@csrf_exempt
def add_venue(request):

    # 1. Check login
    user_id = request.session.get("user_id")

    if not user_id:
        return JsonResponse({
            "error": "Please login first"
        }, status=401)

    # 2. Check Owner role
    if not check_owner_role(request):
        return JsonResponse({
            "error": "Only Owner can add venue"
        }, status=403)

    # 3. Check POST method
    if request.method != "POST":
        return JsonResponse({
            "error": "POST method required"
        }, status=405)

    try:
        # 4. Get data from Postman
        data = json.loads(request.body)

        # 5. Validate using Venue model
        venue = Venue(**data)

        # 6. Prepare venue data
        venue_data = {
            "owner_id": user_id,
            "venue_name": venue.venue_name,
            "location": venue.location,
            "description": venue.description,
            "court_count": venue.court_count,
           "opening_time": venue.opening_time.strftime("%H:%M:%S"),
"closing_time": venue.closing_time.strftime("%H:%M:%S"),
            "hourly_price": venue.hourly_price,
            "latitude": float(venue.latitude),
            "longitude": float(venue.longitude)
        }

        # 7. Save in MongoDB
        result = venues_collection.insert_one(venue_data)

        return JsonResponse({
            "message": "Venue added successfully",
            "venue_id": str(result.inserted_id),
            "venue_name": venue.venue_name
        }, status=201)

    except ValidationError as e:

        # 8. Check latitude and longitude errors
        errors = e.errors()

        for error in errors:
            if error["loc"][0] in ["latitude", "longitude"]:
                return JsonResponse({
                    "error": "Invalid latitude or longitude. Please enter valid coordinate values."
                }, status=400)

        return JsonResponse({
            "error": errors
        }, status=400)

    except json.JSONDecodeError:
        return JsonResponse({
            "error": "Invalid JSON data"
        }, status=400)

    except Exception as e:
        return JsonResponse({
            "error": str(e)
        }, status=500)



@csrf_exempt
def view_venues(request):

    # 1. Check login
    user_id = request.session.get("user_id")

    if not user_id:
        return JsonResponse({
            "error": "Please login first"
        }, status=401)

    # 2. Check GET method
    if request.method != "GET":
        return JsonResponse({
            "error": "GET method required"
        }, status=405)

    # 3. Get logged-in user's roles
    user_roles = request.session.get("roles", [])

    # 4. Owner login
    if "owner" in user_roles:

        venues = list(venues_collection.find({
            "owner_id": user_id
        }))

    # 5. Customer login
    elif "customer" in user_roles:

        venues = list(venues_collection.find())

    else:
        return JsonResponse({
            "error": "You don't have permission to view venues"
        }, status=403)

    # 6. Convert ObjectId to string
    for venue in venues:
        venue["_id"] = str(venue["_id"])

    return JsonResponse({
        "message": "Venues fetched successfully",
        "venues": venues
    }, status=200)
    

@csrf_exempt
def update_venue(request):

    # 1. Check login
    user_id = request.session.get("user_id")

    if not user_id:
        return JsonResponse({
            "error": "Please login first"
        }, status=401)

    # 2. Check Owner role
    if not check_owner_role(request):
        return JsonResponse({
            "error": "Only Owner can update venue"
        }, status=403)

    # 3. Check PUT method
    if request.method != "PUT":
        return JsonResponse({
            "error": "PUT method required"
        }, status=405)

    try:
        # 4. Get data from Postman
        data = json.loads(request.body)

        venue_id = data.get("venue_id")

        if not venue_id:
            return JsonResponse({
                "error": "Venue ID is required"
            }, status=400)

        # 5. Check valid ObjectId
        if not ObjectId.is_valid(venue_id):
            return JsonResponse({
                "error": "Invalid Venue ID"
            }, status=400)

        # 6. Find venue
        venue = venues_collection.find_one({
            "_id": ObjectId(venue_id)
        })

        if not venue:
            return JsonResponse({
                "error": "Venue not found"
            }, status=404)

        # 7. Check owner
        if venue.get("owner_id") != user_id:
            return JsonResponse({
                "error": "This venue does not belong to you"
            }, status=403)

        # 8. Prepare update data
        update_data = {
            key: value
            for key, value in data.items()
            if key in [
                "venue_name",
                "location",
                "description",
                "court_count",
                "opening_time",
                "closing_time",
                "hourly_price",
                "latitude",
                "longitude"
            ]
        }

        if not update_data:
            return JsonResponse({
                "error": "No venue details provided"
            }, status=400)

        # 9. Validate data
        updated_venue = Venue(**{
            **venue,
            **update_data
        })

        update_data = updated_venue.model_dump()

        update_data["opening_time"] = updated_venue.opening_time.strftime("%H:%M:%S")
        update_data["closing_time"] = updated_venue.closing_time.strftime("%H:%M:%S")
        update_data["latitude"] = float(updated_venue.latitude)
        update_data["longitude"] = float(updated_venue.longitude)

        # 10. Update MongoDB
        venues_collection.update_one(
            {
                "_id": ObjectId(venue_id),
                "owner_id": user_id
            },
            {
                "$set": update_data
            }
        )

        return JsonResponse({
            "message": "Venue updated successfully"
        }, status=200)

    except (ValidationError, ValueError) as e:
        return JsonResponse({
            "error": str(e)
        }, status=400)

    except json.JSONDecodeError:
        return JsonResponse({
            "error": "Invalid JSON data"
        }, status=400)

    except Exception as e:
        return JsonResponse({
            "error": str(e)
        }, status=500)



@csrf_exempt
def delete_venue(request):

    # 1. Check login
    user_id = request.session.get("user_id")

    if not user_id:
        return JsonResponse({
            "error": "Please login first"
        }, status=401)

    # 2. Check Owner role
    if not check_owner_role(request):
        return JsonResponse({
            "error": "Only Owner can delete venue"
        }, status=403)

    # 3. Check DELETE method
    if request.method != "DELETE":
        return JsonResponse({
            "error": "DELETE method required"
        }, status=405)

    try:
        # 4. Get data
        data = json.loads(request.body)

        venue_id = data.get("venue_id")

        if not venue_id:
            return JsonResponse({
                "error": "Venue ID is required"
            }, status=400)

        # 5. Validate venue ID
        if not ObjectId.is_valid(venue_id):
            return JsonResponse({
                "error": "Invalid Venue ID"
            }, status=400)

        # 6. Delete owner's venue
        result = venues_collection.delete_one({
            "_id": ObjectId(venue_id),
            "owner_id": user_id
        })

        if result.deleted_count == 0:
            return JsonResponse({
                "error": "Venue not found"
            }, status=404)

        return JsonResponse({
            "message": "Venue deleted successfully"
        }, status=200)

    except json.JSONDecodeError:
        return JsonResponse({
            "error": "Invalid JSON data"
        }, status=400)

    except Exception as e:
        return JsonResponse({
            "error": str(e)
        }, status=500)



@csrf_exempt
def upload_venue_photos(request):

    # 1. Check login
    user_id = request.session.get("user_id")

    if not user_id:
        return JsonResponse({
            "error": "Please login first"
        }, status=401)

    # 2. Check Owner role
    if not check_owner_role(request):
        return JsonResponse({
            "error": "Only Owner can upload photos"
        }, status=403)

    # 3. Check POST method
    if request.method != "POST":
        return JsonResponse({
            "error": "POST method required"
        }, status=405)

    try:
        # 4. Get Venue ID
        venue_id = request.POST.get("venue_id")

        if not venue_id:
            return JsonResponse({
                "error": "Venue ID is required"
            }, status=400)

        if not ObjectId.is_valid(venue_id):
            return JsonResponse({
                "error": "Invalid Venue ID"
            }, status=400)

        # 5. Check venue belongs to owner
        venue = venues_collection.find_one({
            "_id": ObjectId(venue_id),
            "owner_id": user_id
        })

        if not venue:
            return JsonResponse({
                "error": "Venue not found"
            }, status=404)

        # 6. Get uploaded photos
        photos = request.FILES.getlist("photos")

        if not photos:
            return JsonResponse({
                "error": "Please upload at least one photo"
            }, status=400)

        # 7. Create storage folder
        upload_path = os.path.join(
            settings.MEDIA_ROOT,
            "venue_photos"
        )

        os.makedirs(upload_path, exist_ok=True)

        storage = FileSystemStorage(
            location=upload_path,
            base_url="/media/venue_photos/"
        )

        photo_urls = []

        # 8. Save photos
        for photo in photos:

            if photo.content_type not in [
                "image/jpeg",
                "image/png",
                "image/webp"
            ]:
                return JsonResponse({
                    "error": "Only JPG, PNG and WEBP images are allowed"
                }, status=400)

            filename = storage.save(photo.name, photo)

            photo_url = request.build_absolute_uri(
                "/media/venue_photos/" + filename
            )

            photo_urls.append(photo_url)

        # 9. Save photo URLs in MongoDB
        venues_collection.update_one(
            {
                "_id": ObjectId(venue_id),
                "owner_id": user_id
            },
            {
                "$push": {
                    "photos": {
                        "$each": photo_urls
                    }
                }
            }
        )

        return JsonResponse({
            "message": "Venue photos uploaded successfully",
            "photos": photo_urls
        }, status=201)

    except Exception as e:
        return JsonResponse({
            "error": str(e)
        }, status=500)
        

        

@csrf_exempt
def edit_venue_photos(request):

    # 1. Check login
    user_id = request.session.get("user_id")

    if not user_id:
        return JsonResponse({
            "error": "Please login first"
        }, status=401)

    # 2. Check Owner role
    if not check_owner_role(request):
        return JsonResponse({
            "error": "Only Owner can edit photos"
        }, status=403)

    # 3. Check POST method
    if request.method != "POST":
        return JsonResponse({
            "error": "POST method required"
        }, status=405)

    try:
        # 4. Get Venue ID
        venue_id = request.POST.get("venue_id")

        if not venue_id:
            return JsonResponse({
                "error": "Venue ID is required"
            }, status=400)

        if not ObjectId.is_valid(venue_id):
            return JsonResponse({
                "error": "Invalid Venue ID"
            }, status=400)

        # 5. Get one old photo URL
        old_photo = request.POST.get("old_photo")

        if not old_photo:
            return JsonResponse({
                "error": "Old photo is required"
            }, status=400)

        # 6. Check venue belongs to owner
        venue = venues_collection.find_one({
            "_id": ObjectId(venue_id),
            "owner_id": user_id
        })

        if not venue:
            return JsonResponse({
                "error": "Venue not found"
            }, status=404)

        existing_photos = venue.get("photos", [])

        # 7. Check old photo exists
        if old_photo not in existing_photos:
            return JsonResponse({
                "error": "Old photo not found"
            }, status=404)

        # 8. Get one new photo
        new_photo = request.FILES.get("photo")

        if not new_photo:
            return JsonResponse({
                "error": "Please upload a new photo"
            }, status=400)

        # 9. Validate image type
        if new_photo.content_type not in [
            "image/jpeg",
            "image/png",
            "image/webp"
        ]:
            return JsonResponse({
                "error": "Only JPG, PNG and WEBP images are allowed"
            }, status=400)

        # 10. Create storage
        upload_path = os.path.join(
            settings.MEDIA_ROOT,
            "venue_photos"
        )

        os.makedirs(upload_path, exist_ok=True)

        storage = FileSystemStorage(
            location=upload_path,
            base_url="/media/venue_photos/"
        )

        # 11. Save new photo
        filename = storage.save(
            new_photo.name,
            new_photo
        )

        new_photo_url = request.build_absolute_uri(
            "/media/venue_photos/" + filename
        )

        # 12. Replace only selected photo
        updated_photos = [
            new_photo_url if photo == old_photo else photo
            for photo in existing_photos
        ]

        # 13. Update MongoDB
        result = venues_collection.update_one(
            {
                "_id": ObjectId(venue_id),
                "owner_id": user_id
            },
            {
                "$set": {
                    "photos": updated_photos
                }
            }
        )

        if result.modified_count != 1:
            storage.delete(filename)

            return JsonResponse({
                "error": "Photo update failed"
            }, status=500)

        # 14. Delete old photo file
        old_filename = os.path.basename(
            old_photo.split("?")[0]
        )

        storage.delete(old_filename)

        return JsonResponse({
            "message": "Venue photo updated successfully",
            "photos": updated_photos
        }, status=200)

    except Exception as e:
        return JsonResponse({
            "error": str(e)
        }, status=500)

@csrf_exempt
def delete_venue_photos(request):

    # 1. Check login
    user_id = request.session.get("user_id")

    if not user_id:
        return JsonResponse({
            "error": "Please login first"
        }, status=401)

    # 2. Check Owner role
    if not check_owner_role(request):
        return JsonResponse({
            "error": "Only Owner can delete photos"
        }, status=403)

    # 3. Check DELETE method
    if request.method != "DELETE":
        return JsonResponse({
            "error": "DELETE method required"
        }, status=405)

    try:
        # 4. Get data
        data = json.loads(request.body)

        venue_id = data.get("venue_id")
        photo_urls = data.get("photo_urls")

        if not venue_id:
            return JsonResponse({
                "error": "Venue ID is required"
            }, status=400)

        if not ObjectId.is_valid(venue_id):
            return JsonResponse({
                "error": "Invalid Venue ID"
            }, status=400)

        if not isinstance(photo_urls, list) or not photo_urls:
            return JsonResponse({
                "error": "Please provide photo URLs"
            }, status=400)

        # 5. Check venue belongs to owner
        venue = venues_collection.find_one({
            "_id": ObjectId(venue_id),
            "owner_id": user_id
        })

        if not venue:
            return JsonResponse({
                "error": "Venue not found"
            }, status=404)

        existing_photos = venue.get("photos", [])

        # 6. Check requested photos belong to this venue
        if not all(photo in existing_photos for photo in photo_urls):
            return JsonResponse({
                "error": "One or more photos not found"
            }, status=404)

        # 7. Delete files from storage
        storage = FileSystemStorage(
            location=os.path.join(
                settings.MEDIA_ROOT,
                "venue_photos"
            )
        )

        for photo_url in photo_urls:
            filename = os.path.basename(
                photo_url.split("?")[0]
            )
            storage.delete(filename)

        # 8. Remove URLs from MongoDB
        venues_collection.update_one(
            {
                "_id": ObjectId(venue_id),
                "owner_id": user_id
            },
            {
                "$pull": {
                    "photos": {
                        "$in": photo_urls
                    }
                }
            }
        )

        return JsonResponse({
            "message": "Venue photos deleted successfully",
            "deleted_photos": photo_urls
        }, status=200)

    except Exception as e:
        return JsonResponse({
            "error": str(e)
        }, status=500)        
        
        
        
     # OWNER DASHBOARD
@csrf_exempt
def owner_dashboard(request):

    # 1. Check login
    user_id = request.session.get("user_id")

    if not user_id:
        return JsonResponse({
            "error": "Please login first"
        }, status=401)

    # 2. Check Owner role
    if not check_owner_role(request):
        return JsonResponse({
            "error": "Only Owner can view dashboard"
        }, status=403)

    # 3. Check GET method
    if request.method != "GET":
        return JsonResponse({
            "error": "GET method required"
        }, status=405)

    try:

        # 4. Get owner's venues
        venues = list(venues_collection.find({
            "owner_id": user_id
        }))

        venue_list = []

        # 5. Convert MongoDB data
        for venue in venues:

            venue_list.append({
                "venue_id": str(venue["_id"]),
                "venue_name": venue.get("venue_name"),
                "location": venue.get("location"),
                "description": venue.get("description"),
                "court_count": venue.get("court_count"),
                "opening_time": venue.get("opening_time"),
                "closing_time": venue.get("closing_time"),
                "hourly_price": venue.get("hourly_price"),
                "latitude": venue.get("latitude"),
                "longitude": venue.get("longitude")
            })

        # 6. Count total venues
        total_venues = len(venue_list)

        # 7. Count total courts
        total_courts = sum(
            venue.get("court_count") or 0
            for venue in venue_list
        )

        # 8. Return dashboard
        return JsonResponse({
            # "message": "Owner Dashboard fetched successfully",
            "total_venues": total_venues,
            "total_courts": total_courts,
            "venues": venue_list
        }, status=200)

    except Exception as e:

        return JsonResponse({
            "error": str(e)
        }, status=500)