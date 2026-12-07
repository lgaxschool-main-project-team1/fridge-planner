import 'job_backend.dart';
import 'oneeat_api.dart';
import 'school_meal_models.dart';

/// 급식(그래프 C) 화면이 쓰는 기능. 실연동과 시연 시뮬레이터가 같은 계약을 따른다.
/// [jobs]는 급식 등록 작업의 조회·응답에 쓴다(실연동은 저녁 계획과 같은 작업 API).
abstract class SchoolMealBackend {
  bool get isMock;
  JobBackend get jobs;
  Future<MealSourceState> source();
  Future<MealSourceState> putSource({required int expectedVersion, required String kind, String? schoolId, String? institutionName});
  Future<(List<SchoolSummary>, int?)> searchSchools(String q, {int page = 1});
  Future<(String?, List<SchoolMealDay>)> meals(String start, String end);
  Future<String> importNeis(String start, String end);
  Future<String> importPhoto(String institutionName, String imageId);
}

class LiveSchoolMealBackend implements SchoolMealBackend {
  LiveSchoolMealBackend(this.api, this.hid, this.jobs);
  final OneEatApi api;
  final String hid;
  @override
  final JobBackend jobs;

  @override
  bool get isMock => false;
  @override
  Future<MealSourceState> source() => api.mealSource(hid);
  @override
  Future<MealSourceState> putSource({required int expectedVersion, required String kind, String? schoolId, String? institutionName}) =>
      api.putMealSource(hid, expectedVersion: expectedVersion, kind: kind, schoolId: schoolId, institutionName: institutionName);
  @override
  Future<(List<SchoolSummary>, int?)> searchSchools(String q, {int page = 1}) => api.searchSchools(q, page: page);
  @override
  Future<(String?, List<SchoolMealDay>)> meals(String start, String end) => api.schoolMeals(hid, start, end);
  @override
  Future<String> importNeis(String start, String end) => api.importNeisMeals(hid, start, end);
  @override
  Future<String> importPhoto(String institutionName, String imageId) => api.importSchedulePhoto(hid, institutionName, imageId);
}
