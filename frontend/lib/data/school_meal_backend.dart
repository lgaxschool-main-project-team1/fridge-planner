import 'job_backend.dart';
import 'oneeat_api.dart';
import 'school_meal_models.dart';

/// 급식(그래프 C) 화면이 쓰는 기능. 실연동과 시연 시뮬레이터가 같은 계약을 따른다.
/// 급식 출처는 아이마다 하나다(형제가 다른 기관에 다닐 수 있다). [childId]는 프로필 아이 member_id(시연은 예시 아이 ID).
/// [jobs]는 급식 등록 작업의 조회·응답에 쓴다(실연동은 저녁 계획과 같은 작업 API).
abstract class SchoolMealBackend {
  bool get isMock;
  JobBackend get jobs;

  /// 아이별 출처(부모만). 출처가 없는 아이는 version 0·source null.
  Future<List<MealSourceState>> sources();

  /// 아이 한 명의 출처. 목록에 없는 아이도 version 0·source null로 돌려준다.
  Future<MealSourceState> source(String childId) async =>
      (await sources()).where((s) => s.childId == childId).firstOrNull ?? MealSourceState(0, null, childId: childId);

  Future<MealSourceState> putSource(String childId,
      {required int expectedVersion, required String kind, String? schoolId, String? institutionName});
  Future<(List<SchoolSummary>, int?)> searchSchools(String q, {int page = 1});
  Future<(String?, List<SchoolMealDay>)> meals(String childId, String start, String end);
  Future<String> importNeis(String childId, String start, String end);
  Future<String> importPhoto(String childId, String institutionName, String imageId);
}

class LiveSchoolMealBackend extends SchoolMealBackend {
  LiveSchoolMealBackend(this.api, this.hid, this.jobs);
  final OneEatApi api;
  final String hid;
  @override
  final JobBackend jobs;

  @override
  bool get isMock => false;
  @override
  Future<List<MealSourceState>> sources() => api.mealSources(hid);
  @override
  Future<MealSourceState> putSource(String childId,
          {required int expectedVersion, required String kind, String? schoolId, String? institutionName}) =>
      api.putMealSource(hid, childId,
          expectedVersion: expectedVersion, kind: kind, schoolId: schoolId, institutionName: institutionName);
  @override
  Future<(List<SchoolSummary>, int?)> searchSchools(String q, {int page = 1}) => api.searchSchools(q, page: page);
  @override
  Future<(String?, List<SchoolMealDay>)> meals(String childId, String start, String end) =>
      api.schoolMeals(hid, childId, start, end);
  @override
  Future<String> importNeis(String childId, String start, String end) => api.importNeisMeals(hid, childId, start, end);
  @override
  Future<String> importPhoto(String childId, String institutionName, String imageId) =>
      api.importSchedulePhoto(hid, childId, institutionName, imageId);
}
