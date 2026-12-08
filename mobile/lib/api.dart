import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

enum ApiFailureType { authentication, network, response, storage, request }

class ApiException implements Exception {
  const ApiException(
    this.message, {
    this.statusCode,
    this.kind = ApiFailureType.request,
    this.cause,
  });

  final String message;
  final int? statusCode;
  final ApiFailureType kind;
  final Object? cause;

  @override
  String toString() => message;
}

class CrmApi {
  CrmApi._();

  static const _configuredBaseUrl = String.fromEnvironment('API_BASE_URL');
  static const _tokenKey = 'crm_access_token';
  static const _secureStorage = FlutterSecureStorage();
  static String? _token;

  static String get baseUrl {
    if (_configuredBaseUrl.isNotEmpty) {
      return _configuredBaseUrl.replaceFirst(RegExp(r'/$'), '');
    }
    if (!kIsWeb && Platform.isAndroid) return 'http://10.0.2.2:8001';
    return 'http://127.0.0.1:8001';
  }

  static Future<void> restoreToken() async {
    try {
      _token = await _secureStorage.read(key: _tokenKey);
    } catch (error) {
      throw ApiException(
        'Could not read the saved sign-in session from this device.',
        kind: ApiFailureType.storage,
        cause: error,
      );
    }
  }

  static Future<void> saveToken(String token) async {
    try {
      await _secureStorage.write(key: _tokenKey, value: token);
    } catch (error) {
      _token = null;
      throw ApiException(
        'Could not securely save your sign-in session. Check device or '
        'browser storage settings and try again.',
        kind: ApiFailureType.storage,
        cause: error,
      );
    }
    _token = token;
  }

  static Future<void> clearToken() async {
    _token = null;
    try {
      await _secureStorage.delete(key: _tokenKey);
      final preferences = await SharedPreferences.getInstance();
      await preferences.remove(_tokenKey);
      await preferences.remove('crm_user_role');
    } catch (error) {
      throw ApiException(
        'Could not clear the saved sign-in session from this device.',
        kind: ApiFailureType.storage,
        cause: error,
      );
    }
  }

  static Future<Map<String, dynamic>> login(
    String email,
    String password,
  ) async {
    late final http.Response response;
    try {
      response = await http.post(
        Uri.parse('$baseUrl/auth/login'),
        headers: const {'Content-Type': 'application/json'},
        body: jsonEncode({'email': email.trim(), 'password': password}),
      );
    } on http.ClientException catch (error) {
      throw ApiException(
        'Could not connect to the CRM server. Check your connection and try '
        'again.',
        kind: ApiFailureType.network,
        cause: error,
      );
    } on SocketException catch (error) {
      throw ApiException(
        'Could not connect to the CRM server. Check your connection and try '
        'again.',
        kind: ApiFailureType.network,
        cause: error,
      );
    } on TimeoutException catch (error) {
      throw ApiException(
        'The CRM server took too long to respond. Please try again.',
        kind: ApiFailureType.network,
        cause: error,
      );
    }

    final decoded = _decode(response);
    if (decoded is! Map) {
      throw const ApiException(
        'The server returned an unexpected login response.',
        kind: ApiFailureType.response,
      );
    }
    final body = _asMap(decoded);
    final token = body['access_token'];
    if (token is! String || token.isEmpty) {
      throw const ApiException(
        'The server response did not contain an access token.',
        kind: ApiFailureType.response,
      );
    }
    if (body['user'] is! Map) {
      throw const ApiException(
        'The server response did not contain a valid user profile.',
        kind: ApiFailureType.response,
      );
    }
    final user = _asMap(body['user']);
    final roleId = user['user_type_id'];
    if (roleId is! num || roleId < 1 || roleId > 3) {
      throw const ApiException(
        'The server response did not contain a supported CRM role.',
        kind: ApiFailureType.response,
      );
    }
    await saveRole(roleId.toInt());
    await saveToken(token);
    return user;
  }

  static Future<Map<String, dynamic>> currentUser() async {
    final path = switch (await role()) {
      1 => '/admin/me',
      2 => '/staff/business-manager/me',
      3 => '/staff/sales-person/me',
      _ => throw const ApiException('This account has an unsupported role.'),
    };
    final result = await get(path);
    return _asMap(result['user']);
  }

  static Future<int> role() async {
    if (_token == null) await restoreToken();
    if (_token == null) return -1;
    try {
      final preferences = await SharedPreferences.getInstance();
      return preferences.getInt('crm_user_role') ?? -1;
    } catch (error) {
      throw ApiException(
        'Could not read the saved CRM role from this device.',
        kind: ApiFailureType.storage,
        cause: error,
      );
    }
  }

  static Future<void> saveRole(int roleId) async {
    try {
      final preferences = await SharedPreferences.getInstance();
      final saved = await preferences.setInt('crm_user_role', roleId);
      if (!saved) {
        throw StateError('The role preference was not saved.');
      }
    } catch (error) {
      throw ApiException(
        'Could not save your CRM role on this device.',
        kind: ApiFailureType.storage,
        cause: error,
      );
    }
  }

  static Future<Map<String, dynamic>> get(
    String path, {
    Map<String, String>? query,
  }) async {
    final uri = Uri.parse('$baseUrl$path').replace(queryParameters: query);
    final response = await http.get(uri, headers: await _headers());
    return _asMap(_decode(response));
  }

  static Future<Map<String, dynamic>> post(
    String path, {
    Map<String, dynamic>? body,
  }) async {
    final response = await http.post(
      Uri.parse('$baseUrl$path'),
      headers: await _headers(json: true),
      body: body == null ? null : jsonEncode(body),
    );
    return _asMap(_decode(response));
  }

  static Future<Map<String, dynamic>> patch(
    String path, {
    Map<String, dynamic>? body,
  }) async {
    final response = await http.patch(
      Uri.parse('$baseUrl$path'),
      headers: await _headers(json: true),
      body: body == null ? null : jsonEncode(body),
    );
    return _asMap(_decode(response));
  }

  static Future<Map<String, dynamic>> put(
    String path, {
    Map<String, dynamic>? body,
  }) async {
    final response = await http.put(
      Uri.parse('$baseUrl$path'),
      headers: await _headers(json: true),
      body: body == null ? null : jsonEncode(body),
    );
    return _asMap(_decode(response));
  }

  static Future<Map<String, dynamic>> multipart(
    String path, {
    required Map<String, String> fields,
    String? fileField,
    String? fileName,
    List<int>? fileBytes,
    bool put = false,
  }) async {
    final request = http.MultipartRequest(
      put ? 'PUT' : 'POST',
      Uri.parse('$baseUrl$path'),
    );
    final headers = await _headers();
    request.headers.addAll(headers);
    request.fields.addAll(fields);
    if (fileField != null && fileBytes != null) {
      request.files.add(
        http.MultipartFile.fromBytes(
          fileField,
          fileBytes,
          filename: fileName ?? 'upload.bin',
        ),
      );
    }
    final streamed = await request.send();
    final response = await http.Response.fromStream(streamed);
    return _asMap(_decode(response));
  }

  static Future<void> delete(String path) async {
    final response = await http.delete(
      Uri.parse('$baseUrl$path'),
      headers: await _headers(),
    );
    if (response.statusCode < 200 || response.statusCode >= 300) {
      _throwResponse(response);
    }
  }

  static Future<Map<String, String>> _headers({bool json = false}) async {
    if (_token == null) await restoreToken();
    return {
      if (json) 'Content-Type': 'application/json',
      if (_token != null) 'Authorization': 'Bearer $_token',
    };
  }

  static dynamic _decode(http.Response response) {
    if (response.statusCode < 200 || response.statusCode >= 300) {
      _throwResponse(response);
    }
    if (response.body.isEmpty) return <String, dynamic>{};
    try {
      return jsonDecode(response.body);
    } on FormatException {
      throw const ApiException(
        'The server returned an invalid response.',
        kind: ApiFailureType.response,
      );
    }
  }

  static Never _throwResponse(http.Response response) {
    var message = 'Request failed (${response.statusCode}).';
    try {
      final body = jsonDecode(response.body);
      if (body is Map) {
        final detail = body['detail'] ?? body['message'];
        if (detail is String && detail.isNotEmpty) {
          message = detail;
        } else if (detail is List) {
          message = detail
              .map((entry) {
                if (entry is Map && entry['msg'] is String) return entry['msg'];
                return entry.toString();
              })
              .join('\n');
        }
      }
    } on FormatException {
      if (response.statusCode == 401) {
        message = 'Your session expired. Please sign in again.';
      }
    }
    throw ApiException(
      message,
      statusCode: response.statusCode,
      kind: response.statusCode == 401
          ? ApiFailureType.authentication
          : ApiFailureType.request,
    );
  }

  static Map<String, dynamic> _asMap(dynamic value) {
    if (value is Map<String, dynamic>) return value;
    if (value is Map) return value.map((key, item) => MapEntry('$key', item));
    return <String, dynamic>{};
  }
}
